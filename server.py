"""Agent Work Display server.

Agents post their plan and progress over HTTP; browsers get live updates over a
WebSocket. Users can send feedback to an agent from the page, and the agent
picks it up with a (long-polling) GET.

Run:  .venv/bin/python server.py [--host 127.0.0.1] [--port 8765]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shlex
import time
import uuid
from pathlib import Path

from aiohttp import WSMsgType, web

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
DEFAULT_STATE = ROOT / "data" / "state.json"
MAX_EVENTS = 1000
STATUSES = {"pending", "in_progress", "done", "failed", "skipped", "blocked"}
AGENT_STATES = {"working", "idle", "waiting", "done", "error"}


# --------------------------------------------------------------------------- migrations
# Ordered, forward-only steps for data/state.json. Step N moves the data from version N
# to N+1. Never edit a step that has shipped: add a new one at the end.


def migrate_0_to_1(data: dict) -> dict:
    """Version 0: a file without a version. Fill in fields that version 1 requires."""
    for name, agent in data.get("agents", {}).items():
        agent.setdefault("name", name)
        for key, default in (("state", "idle"), ("message", ""), ("goal", ""), ("tasks", []),
                             ("events", []), ("feedback", []), ("created", 0), ("updated", 0)):
            agent.setdefault(key, default)
    return data


MIGRATIONS = [migrate_0_to_1]
STATE_VERSION = len(MIGRATIONS)


def migrate(data: dict) -> dict:
    version = data.get("version", 0)
    if version > STATE_VERSION:
        raise SystemExit(f"state file has version {version}, but this server knows only "
                         f"{STATE_VERSION}: it was written by newer code")
    for step in MIGRATIONS[version:]:
        data = step(data)
    data["version"] = STATE_VERSION
    return data


def now() -> float:
    return time.time()


class BadRequest(web.HTTPBadRequest):
    def __init__(self, message: str):
        super().__init__(text=json.dumps({"error": message}), content_type="application/json")


# --------------------------------------------------------------------------- state


class Store:
    """All agent state, persisted as one JSON file."""

    def __init__(self, path: Path):
        self.path = path
        self.agents: dict[str, dict] = {}
        self.clients: set[web.WebSocketResponse] = set()
        self.feedback_signals: dict[str, asyncio.Event] = {}
        self.load()

    # ---- persistence

    def load(self) -> None:
        if not self.path.exists():
            return
        data = migrate(json.loads(self.path.read_text()))
        self.agents = data.get("agents", {})

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": STATE_VERSION, "agents": self.agents}, indent=1))
        os.replace(tmp, self.path)

    # ---- agents

    def agent(self, name: str, create: bool = True) -> dict:
        if name not in self.agents:
            if not create:
                raise web.HTTPNotFound(text=json.dumps({"error": f"no agent {name!r}"}),
                                       content_type="application/json")
            self.agents[name] = {
                "name": name,
                "state": "idle",
                "message": "",
                "goal": "",
                "tasks": [],
                "events": [],
                "feedback": [],
                "created": now(),
                "updated": now(),
            }
        return self.agents[name]

    def event(self, agent: dict, kind: str, message: str = "", **extra) -> None:
        ev = {"ts": now(), "kind": kind, "message": message}
        ev.update({k: v for k, v in extra.items() if v is not None})
        agent["events"].append(ev)
        del agent["events"][:-MAX_EVENTS]

    async def changed(self, agent: dict) -> None:
        agent["updated"] = now()
        self.save()
        await self.broadcast({"type": "agent", "agent": agent})

    async def broadcast(self, msg: dict) -> None:
        text = json.dumps(msg)
        for ws in list(self.clients):
            try:
                await ws.send_str(text)
            except (ConnectionResetError, RuntimeError):
                self.clients.discard(ws)

    def signal(self, name: str) -> asyncio.Event:
        return self.feedback_signals.setdefault(name, asyncio.Event())


# --------------------------------------------------------------------------- tasks


def normalize_tasks(items, prefix: str = "") -> list[dict]:
    """Accept tasks as strings or dicts; give every task an id and default fields."""
    if not isinstance(items, list):
        raise BadRequest("tasks must be a list")
    out = []
    for i, item in enumerate(items, 1):
        if isinstance(item, str):
            item = {"title": item}
        if not isinstance(item, dict) or not str(item.get("title", "")).strip():
            raise BadRequest(f"task {prefix}{i} needs a title")
        tid = str(item.get("id") or f"{prefix}{i}")
        status = item.get("status", "pending")
        if status not in STATUSES:
            raise BadRequest(f"task {tid}: unknown status {status!r}")
        out.append({
            "id": tid,
            "title": str(item["title"]).strip(),
            "status": status,
            "note": str(item.get("note", "")),
            "subtasks": normalize_tasks(item.get("subtasks", []), f"{tid}."),
        })
    return out


def iter_tasks(tasks):
    for t in tasks:
        yield t
        yield from iter_tasks(t["subtasks"])


def find_task(agent: dict, tid: str) -> dict:
    for t in iter_tasks(agent["tasks"]):
        if t["id"] == tid:
            return t
    raise web.HTTPNotFound(text=json.dumps({"error": f"no task {tid!r}"}), content_type="application/json")


def merge_timestamps(old: list[dict], new: list[dict]) -> None:
    """Keep started/finished times of tasks that survive a plan replacement."""
    previous = {t["id"]: t for t in iter_tasks(old)}
    for t in iter_tasks(new):
        p = previous.get(t["id"], {})
        t.update({k: p[k] for k in ("started", "finished") if k in p})


def apply_status(task: dict, status: str, note: str | None) -> bool:
    """Set a task's status (and note); return True if the status changed."""
    if status not in STATUSES:
        raise BadRequest(f"unknown status {status!r}; use one of {sorted(STATUSES)}")
    old = task["status"]
    task["status"] = status
    if note is not None:
        task["note"] = note
    if status == "in_progress" and "started" not in task:
        task["started"] = now()
    if status in {"done", "failed", "skipped"}:
        task["finished"] = now()
    return old != status


# --------------------------------------------------------------------------- http


async def body(request: web.Request) -> dict:
    if not request.can_read_body:
        return {}
    try:
        data = await request.json()
    except json.JSONDecodeError as e:
        raise BadRequest(f"invalid JSON: {e}")
    if not isinstance(data, dict):
        raise BadRequest("body must be a JSON object")
    return data


routes = web.RouteTableDef()


@routes.get("/")
async def index(request):
    return web.FileResponse(STATIC / "index.html")


@routes.get("/instructions")
async def instructions(request):
    """AGENT_PROMPT.md with this server's URL, the awd.py path and (?agent=) the name filled in."""
    agent = request.query.get("agent", "").strip()
    url = f"{request.scheme}://{request.host}"
    awd = f"python3 {shlex.quote(str(ROOT / 'awd.py'))} --url {url} --agent "
    awd += shlex.quote(agent) if agent else "<name>"
    note = ("" if agent else
            "\nReplace `<name>` with a short name for your tab, such as the task or repo name, and\n"
            "use the same name for the whole session.\n")
    text = (ROOT / "AGENT_PROMPT.md").read_text()
    text = text.replace("{{AWD}}", awd).replace("{{AGENT_NOTE}}", note)
    return web.Response(text=text, content_type="text/markdown", charset="utf-8")


@routes.get("/api/agents")
async def list_agents(request):
    return web.json_response(request.app["store"].agents)


@routes.get("/api/agents/{name}")
async def get_agent(request):
    return web.json_response(request.app["store"].agent(request.match_info["name"], create=False))


@routes.patch("/api/agents/{name}")
async def update_agent(request):
    """Agent-level status: {"state": "working", "message": "...", "goal": "..."}"""
    store = request.app["store"]
    data = await body(request)
    agent = store.agent(request.match_info["name"])
    if "state" in data:
        if data["state"] not in AGENT_STATES:
            raise BadRequest(f"unknown state {data['state']!r}; use one of {sorted(AGENT_STATES)}")
        if data["state"] != agent["state"]:
            store.event(agent, "state", str(data.get("message", "")), state=data["state"])
        agent["state"] = data["state"]
    if "message" in data:
        agent["message"] = str(data["message"])
    if "goal" in data:
        agent["goal"] = str(data["goal"])
    await store.changed(agent)
    return web.json_response({"ok": True})


@routes.delete("/api/agents/{name}")
async def delete_agent(request):
    store = request.app["store"]
    name = request.match_info["name"]
    store.agent(name, create=False)
    del store.agents[name]
    store.save()
    await store.broadcast({"type": "removed", "name": name})
    return web.json_response({"ok": True})


@routes.put("/api/agents/{name}/plan")
async def put_plan(request):
    """Replace the task list: {"goal": "...", "tasks": [...]}"""
    store = request.app["store"]
    data = await body(request)
    agent = store.agent(request.match_info["name"])
    tasks = normalize_tasks(data.get("tasks", []))
    ids = [t["id"] for t in iter_tasks(tasks)]
    if len(ids) != len(set(ids)):
        raise BadRequest("task ids must be unique")
    merge_timestamps(agent["tasks"], tasks)
    agent["tasks"] = tasks
    if "goal" in data:
        agent["goal"] = str(data["goal"])
    if agent["state"] == "idle":
        agent["state"] = "working"
    store.event(agent, "plan", str(data.get("message", "")) or f"plan with {len(ids)} tasks")
    await store.changed(agent)
    return web.json_response({"ok": True, "ids": ids})


@routes.post("/api/agents/{name}/tasks")
async def add_task(request):
    """Add one task: {"title": "...", "id": "...", "parent": "...", "status": "..."}"""
    store = request.app["store"]
    data = await body(request)
    agent = store.agent(request.match_info["name"])
    parent = data.get("parent")
    siblings = find_task(agent, str(parent))["subtasks"] if parent else agent["tasks"]
    prefix = f"{parent}." if parent else ""
    n = len(siblings) + 1
    existing = {t["id"] for t in iter_tasks(agent["tasks"])}
    while f"{prefix}{n}" in existing:
        n += 1
    item = dict(data)
    item.setdefault("id", f"{prefix}{n}")
    task = normalize_tasks([item], prefix)[0]
    if any(t["id"] in existing for t in iter_tasks([task])):
        raise BadRequest(f"task id {task['id']!r} already exists")
    siblings.append(task)
    store.event(agent, "added", "", task=task["id"], title=task["title"])
    await store.changed(agent)
    return web.json_response({"ok": True, "id": task["id"]})


@routes.patch("/api/agents/{name}/tasks/{tid}")
async def update_task(request):
    """Update one task: {"status": "in_progress", "note": "...", "title": "..."}"""
    store = request.app["store"]
    data = await body(request)
    agent = store.agent(request.match_info["name"], create=False)
    task = find_task(agent, request.match_info["tid"])
    if "title" in data:
        task["title"] = str(data["title"])
    if "status" in data:
        if apply_status(task, data["status"], data.get("note")):
            store.event(agent, "task", data.get("note") or "", task=task["id"],
                        title=task["title"], status=data["status"])
    elif "note" in data:
        task["note"] = str(data["note"])
        store.event(agent, "note", task["note"], task=task["id"], title=task["title"])
    if data.get("status") == "in_progress" and agent["state"] in {"idle", "waiting"}:
        agent["state"] = "working"
    await store.changed(agent)
    return web.json_response({"ok": True})


@routes.delete("/api/agents/{name}/tasks/{tid}")
async def delete_task(request):
    store = request.app["store"]
    agent = store.agent(request.match_info["name"], create=False)
    tid = request.match_info["tid"]

    def remove(tasks):
        for i, t in enumerate(tasks):
            if t["id"] == tid:
                return tasks.pop(i)
            found = remove(t["subtasks"])
            if found:
                return found

    task = remove(agent["tasks"])
    if not task:
        raise web.HTTPNotFound(text=json.dumps({"error": f"no task {tid!r}"}), content_type="application/json")
    store.event(agent, "removed", "", task=tid, title=task["title"])
    await store.changed(agent)
    return web.json_response({"ok": True})


@routes.post("/api/agents/{name}/log")
async def post_log(request):
    """Free-form activity: {"message": "...", "level": "info|warn|error|question", "task": "..."}"""
    store = request.app["store"]
    data = await body(request)
    message = str(data.get("message", "")).strip()
    if not message:
        raise BadRequest("message is required")
    level = data.get("level", "info")
    if level not in {"info", "warn", "error", "question", "success"}:
        raise BadRequest(f"unknown level {level!r}")
    agent = store.agent(request.match_info["name"])
    store.event(agent, "log", message, level=level, task=data.get("task"))
    if level == "question":
        agent["state"] = "waiting"
        agent["message"] = message
    await store.changed(agent)
    return web.json_response({"ok": True})


@routes.get("/api/agents/{name}/feedback")
async def get_feedback(request):
    """Return undelivered user messages and mark them delivered.

    ?wait=N  long-poll up to N seconds (max 600) for at least one message.
    ?peek=1  return them without marking delivered.
    """
    store = request.app["store"]
    name = request.match_info["name"]
    store.agent(name)
    pending = await wait_for_feedback(store, name, parse_wait(request.query.get("wait", 0)))
    if pending and request.query.get("peek") not in {"1", "true"}:
        await mark_delivered(store, store.agent(name), pending)
    return web.json_response({"messages": [{"id": f["id"], "ts": f["ts"], "text": f["text"]} for f in pending]})


def parse_wait(value) -> float:
    try:
        return min(max(float(value), 0), 600)
    except ValueError:
        raise BadRequest("wait must be a number")


async def wait_for_feedback(store: Store, name: str, wait: float) -> list[dict]:
    """Return undelivered messages, waiting up to `wait` seconds for the first one."""
    deadline = time.monotonic() + wait
    while True:
        # Re-read the agent each time: it may have been deleted and re-created while waiting.
        pending = [f for f in store.agent(name)["feedback"] if not f["delivered"]]
        remaining = deadline - time.monotonic()
        if pending or remaining <= 0:
            return pending
        signal = store.signal(name)
        signal.clear()
        try:
            await asyncio.wait_for(signal.wait(), remaining)
        except asyncio.TimeoutError:
            pass


async def mark_delivered(store: Store, agent: dict, pending: list[dict]) -> None:
    for f in pending:
        f["delivered"] = now()
    store.event(agent, "delivered", f"{len(pending)} message(s) read by agent")
    await store.changed(agent)


@routes.post("/api/agents/{name}/feedback")
async def post_feedback(request):
    """Send a message to the agent (the page does this over the WebSocket too)."""
    data = await body(request)
    await add_feedback(request.app["store"], request.match_info["name"], str(data.get("text", "")))
    return web.json_response({"ok": True})


async def add_feedback(store: Store, name: str, text: str) -> None:
    text = text.strip()
    if not text:
        raise BadRequest("text is required")
    agent = store.agent(name)
    agent["feedback"].append({"id": uuid.uuid4().hex[:8], "ts": now(), "text": text, "delivered": None})
    store.event(agent, "feedback", text)
    store.signal(name).set()
    await store.changed(agent)


@routes.get("/ws")
async def websocket(request):
    store: Store = request.app["store"]
    ws = web.WebSocketResponse(heartbeat=30)
    await ws.prepare(request)
    store.clients.add(ws)
    await ws.send_json({"type": "snapshot", "agents": store.agents})
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            try:
                data = json.loads(msg.data)
                if data.get("type") == "feedback":
                    await add_feedback(store, str(data["agent"]), str(data.get("text", "")))
                elif data.get("type") == "delete":
                    name = str(data["agent"])
                    if store.agents.pop(name, None) is not None:
                        store.save()
                        await store.broadcast({"type": "removed", "name": name})
            except (json.JSONDecodeError, KeyError, web.HTTPException) as e:
                await ws.send_json({"type": "error", "error": str(e)})
    finally:
        store.clients.discard(ws)
    return ws


def make_app(state_path: Path) -> web.Application:
    app = web.Application()
    app["store"] = Store(state_path)
    app.add_routes(routes)
    app.router.add_static("/static", STATIC)

    async def close_clients(app):
        for ws in list(app["store"].clients):
            await ws.close()

    app.on_shutdown.append(close_clients)
    return app


def startup_message(host: str, port: int) -> str:
    local = "127.0.0.1" if host in {"0.0.0.0", "::", ""} else host
    url = f"http://{local}:{port}"
    return f"""Agent Work Display on {url}/

To connect an agent, give it this line (replace <my-task>):

  Run curl -s "{url}/instructions?agent=<my-task>" and follow those instructions while you work.

<my-task> is the agent's name: it becomes the tab title on the page and keeps that
agent's plan and messages apart from other agents. Use a short name for the job,
such as login-fix or csv-export, and a different one for each agent running at once.
Reusing a name later continues in the same tab.
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default=os.environ.get("AWD_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("AWD_PORT", 8765)))
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE, help="JSON file for persisted state")
    args = parser.parse_args()
    print(startup_message(args.host, args.port), flush=True)
    web.run_app(make_app(args.state), host=args.host, port=args.port, print=None)


if __name__ == "__main__":
    main()
