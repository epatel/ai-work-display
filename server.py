"""Agent Work Display server.

Agents post their plan and progress over HTTP; browsers get live updates over a
WebSocket. Users can send feedback to an agent from the page, and the agent
picks it up with a (long-polling) GET.

Run:  .venv/bin/python server.py [--host 127.0.0.1] [--port 8765]
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import binascii
import codecs
import json
import mimetypes
import os
import re
import shlex
import shutil
import time
import urllib.parse
import uuid
from pathlib import Path

from aiohttp import WSMsgType, web

import ask
from origin import own_hosts, site_guard

try:
    import fcntl
except ImportError:  # Windows: no lock on the state file
    fcntl = None

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
DEFAULT_STATE = ROOT / "data" / "state.json"
MAX_EVENTS = 1000
MAX_PLANS = 20  # earlier plans kept per agent
MAX_PLAN_LOG = 300  # activity entries kept with each earlier plan
PLAN_LOG_KINDS = {"log", "feedback", "retro", "attachment", "ask"}  # what was said, not each task change
FINISHED = {"done", "skipped", "failed"}
MAX_SUBAGENTS = 30  # per agent; the oldest finished ones make room
MAX_ATTACHMENT = 10 * 1024 * 1024
MAX_BODY = 60 * 1024 * 1024  # a message may carry several images, as base64 (~4/3 the size)
MAX_IMAGES = 6  # per message
# What the person can send: formats agents can open, told by their first bytes.
IMAGE_TYPES = {"image/png": rb"\x89PNG\r\n\x1a\n", "image/jpeg": rb"\xff\xd8\xff", "image/gif": rb"GIF8",
               "image/webp": rb"RIFF....WEBP"}
IMAGE_SUFFIX = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp"}
# Each served set of instructions carries its own session token (awd sends it in this
# header). An agent name belongs to the session that uses it, so two agents cannot
# share a tab. Another session may take the name over once the owner is done, stopped
# with an error, or has not been heard from for TAKEOVER_AFTER seconds.
SESSION_HEADER = "X-AWD-Session"
# A subagent's calls (awd --sub) name the agent it works for in this header, URL-quoted.
# It is stored as an agent of its own, "main:sub", with "parent" set. It can only report:
# the person's messages and questions stay with the main agent.
PARENT_HEADER = "X-AWD-Parent"
TAKEOVER_AFTER = 30 * 60
# Attached files are served under this policy: an attached SVG or HTML file cannot run
# scripts or load anything on this origin, even when opened directly.
MEDIA_CSP = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; sandbox"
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


def migrate_1_to_2(data: dict) -> dict:
    """Version 2 adds questions with ready-made answers."""
    for agent in data.get("agents", {}).values():
        agent.setdefault("questions", [])
    return data


def migrate_2_to_3(data: dict) -> dict:
    """Version 3 adds attachments (files an agent shows to the person)."""
    for agent in data.get("agents", {}).values():
        agent.setdefault("attachments", [])
    return data


def migrate_3_to_4(data: dict) -> dict:
    """Version 4 records which agent session owns each name."""
    for agent in data.get("agents", {}).values():
        agent.setdefault("session", None)
        agent.setdefault("seen", agent.get("updated", 0))
    return data


def migrate_4_to_5(data: dict) -> dict:
    """Version 5 adds retrospectives: an agent's look back at its work, on request."""
    for agent in data.get("agents", {}).values():
        agent.setdefault("retros", [])
    return data


def migrate_5_to_6(data: dict) -> dict:
    """Version 6 adds asks: the person's questions about an agent, answered by Claude."""
    for agent in data.get("agents", {}).values():
        agent.setdefault("asks", [])
    return data


def migrate_6_to_7(data: dict) -> dict:
    """Version 7 keeps earlier plans: a finished plan moves to "plans" when a new one replaces it."""
    for agent in data.get("agents", {}).values():
        agent.setdefault("plans", [])
    return data


def migrate_7_to_8(data: dict) -> dict:
    """Version 8 records when the agent's state last changed ("state_ts"), shown on the page."""
    for agent in data.get("agents", {}).values():
        agent.setdefault("state_ts", agent.get("updated", 0))
    return data


def migrate_8_to_9(data: dict) -> dict:
    """Version 9 adds the detail level the person picks on the page: brief, normal or full."""
    for agent in data.get("agents", {}).values():
        agent.setdefault("detail", "normal")
    return data


def migrate_9_to_10(data: dict) -> dict:
    """Version 10 keeps what was said with each earlier plan; fill it in from the activity."""
    for agent in data.get("agents", {}).values():
        since = 0
        for plan in agent["plans"]:
            plan["log"], plan["until"] = plan_log(agent["events"], plan["tasks"], since, plan["ended"])
            since = plan["until"]
    return data


def migrate_10_to_11(data: dict) -> dict:
    """Version 11 adds images to the person's messages."""
    for agent in data.get("agents", {}).values():
        for message in agent["feedback"]:
            message.setdefault("images", [])
    return data


def migrate_11_to_12(data: dict) -> dict:
    """Version 12 adds subagents: parent is the name of the agent one works for."""
    for agent in data.get("agents", {}).values():
        agent.setdefault("parent", None)
    return data


MIGRATIONS = [migrate_0_to_1, migrate_1_to_2, migrate_2_to_3, migrate_3_to_4, migrate_4_to_5, migrate_5_to_6,
              migrate_6_to_7, migrate_7_to_8, migrate_8_to_9, migrate_9_to_10, migrate_10_to_11,
              migrate_11_to_12]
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
        self.media = path.parent / "media"
        self.agents: dict[str, dict] = {}
        self.clients: set[web.WebSocketResponse] = set()
        self.feedback_signals: dict[str, asyncio.Event] = {}
        self.watchers: dict[str, str] = {}  # agent name -> id of its current awd watch
        # Live usage from Claude Code status lines (awd statusline). In memory only.
        self.cwds: dict[str, tuple[str, float]] = {}  # agent name -> (folder of its awd calls, when)
        self.claude_sessions: dict[str, str] = {}  # agent name -> Claude Code session id of its awd calls
        self.usage: dict = {"limits": None, "contexts": {}}
        self.closing = False
        self.load()

    # ---- persistence

    def load(self) -> None:
        if not self.path.exists():
            return
        data = migrate(json.loads(self.path.read_text()))
        self.agents = data.get("agents", {})
        for agent in self.agents.values():  # answers cut off by a restart
            for item in agent.get("asks", []):
                if item["status"] == "thinking":
                    item.update(status="error", answer="the server restarted before Claude answered")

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
                "parent": None,
                "state": "idle",
                "state_ts": now(),
                "detail": "normal",
                "message": "",
                "goal": "",
                "tasks": [],
                "events": [],
                "feedback": [],
                "questions": [],
                "attachments": [],
                "retros": [],
                "asks": [],
                "plans": [],
                "session": None,
                "seen": now(),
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

    def remove_agent(self, name: str) -> bool:
        agent = self.agents.pop(name, None)
        if agent is None:
            return False
        for att in agent.get("attachments", []):
            (self.media / att["id"]).unlink(missing_ok=True)
        for sub in self.subagents(name):
            self.remove_agent(sub["name"])
        self.save()
        return True

    def subagents(self, name: str) -> list[dict]:
        return [agent for agent in self.agents.values() if agent["parent"] == name]

    def add_file(self, agent: dict, att: dict, raw: bytes) -> None:
        self.media.mkdir(parents=True, exist_ok=True)
        (self.media / att["id"]).write_bytes(raw)
        agent["attachments"].append(att)

    def find_attachment(self, aid: str) -> dict | None:
        for agent in self.agents.values():
            for att in agent.get("attachments", []):
                if att["id"] == aid:
                    return att
        return None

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
        status = item.get("status", item.get("state", "pending"))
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


def leaves(tasks: list[dict]) -> list[dict]:
    return [t for t in iter_tasks(tasks) if not t.get("subtasks")]


def from_person(event: dict) -> bool:
    """A message from the page, or one from the chat, which agents log as "In the chat: ..."."""
    return event["kind"] == "feedback" or (event["kind"] == "log" and event["message"].startswith("In the chat:"))


def plan_log(events: list[dict], tasks: list[dict], since: float, ended: float) -> tuple[list[dict], float]:
    """(what was said during a finished plan, when that stopped). The person's first
    message after the last task finished asks for the next thing: it opens the next plan."""
    finished = max((t["finished"] for t in iter_tasks(tasks) if "finished" in t), default=since)
    until = next((e["ts"] for e in events if finished < e["ts"] < ended and from_person(e)), ended)
    log = [e for e in events if since <= e["ts"] < until and e["kind"] in PLAN_LOG_KINDS]
    return log[-MAX_PLAN_LOG:], until


def archive_finished_plan(agent: dict, new: list[dict]) -> bool:
    """Move a finished plan to agent["plans"] when a plan for new work replaces it.

    New work means different task titles: re-sending the same plan with updated
    statuses keeps it in place. Returns True if the old plan was archived.
    """
    old = agent["tasks"]
    finished = bool(old) and all(t["status"] in FINISHED for t in leaves(old))
    titles = lambda tasks: [t["title"] for t in iter_tasks(tasks)]
    if not finished or titles(old) == titles(new):
        return False
    ended = now()
    since = agent["plans"][-1]["until"] if agent["plans"] else 0
    log, until = plan_log(agent["events"], old, since, ended)
    agent["plans"].append({"goal": agent["goal"], "tasks": old, "ended": ended, "log": log, "until": until})
    del agent["plans"][:-MAX_PLANS]
    return True


def merge_timestamps(old: list[dict], new: list[dict]) -> None:
    """Keep started/finished times of tasks that survive a plan replacement.

    A task survives when both its id and its title are unchanged: a new plan that
    reuses ids 1, 2, 3 for different work starts those tasks fresh.
    """
    previous = {(t["id"], t["title"]): t for t in iter_tasks(old)}
    for t in iter_tasks(new):
        p = previous.get((t["id"], t["title"]), {})
        t.update({k: p[k] for k in ("started", "finished") if k in p})


def apply_status(task: dict, status: str, note: str | None, earlier: bool = False) -> bool:
    """Set a task's status (and note); return True if the status changed.

    earlier=True: the task reached this status before reporting started, so it gets
    no times (the page shows "earlier").
    """
    if status not in STATUSES:
        raise BadRequest(f"unknown status {status!r}; use one of {sorted(STATUSES)}")
    old = task["status"]
    task["status"] = status
    if note is not None:
        task["note"] = note
    if earlier:
        task.pop("started", None)
        task.pop("finished", None)
    elif status == "in_progress" and "started" not in task:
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


def unread(agent: dict) -> int:
    return sum(1 for f in agent["feedback"] if not f["delivered"])


def ok(agent: dict, **extra) -> web.Response:
    """Every agent call reports unread messages, so the agent learns of them at once."""
    return web.json_response({"ok": True, "unread": unread(agent), **extra})


routes = web.RouteTableDef()


@routes.get("/")
async def index(request):
    return web.FileResponse(STATIC / "index.html")


@routes.get("/favicon.ico")
async def favicon(request):
    return web.FileResponse(STATIC / "favicon.svg", headers={"Content-Type": "image/svg+xml"})


@routes.get("/instructions")
async def instructions(request):
    """AGENT_PROMPT.md with this server's URL, the awd.py path and (?agent=) the name filled in."""
    agent = request.query.get("agent", "").strip()
    if agent.startswith("<") and agent.endswith(">"):
        agent = ""  # an unreplaced placeholder: ask the agent to pick a name
    url = f"{request.scheme}://{request.host}"
    session = uuid.uuid4().hex[:12]  # new for every fetch: one per agent session
    awd = f"python3 {shlex.quote(str(request.app['awd']))} "
    if request.app["awd"] == ROOT / "awd.py":  # a placed copy knows our address (see place_awd)
        awd += f"--url {url} "
    awd += f"--session {session} --agent "
    awd += shlex.quote(agent) if agent else "<name>"
    note = ("" if agent else
            "\nReplace `<name>` with a short name for your tab that says what you work on, such as\n"
            "`login-fix` or `csv-export`, and use it for the whole session.\n")
    text = (ROOT / "AGENT_PROMPT.md").read_text()
    detail = request.app["store"].agents.get(agent, {}).get("detail", "normal")
    text = text.replace("{{AWD}}", awd).replace("{{AGENT_NOTE}}", note).replace("{{DETAIL}}", detail)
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
        set_state(agent, data["state"])
    if "message" in data:
        agent["message"] = str(data["message"])
    if "goal" in data:
        agent["goal"] = str(data["goal"])
    await store.changed(agent)
    return ok(agent)


@routes.delete("/api/agents/{name}")
async def delete_agent(request):
    store = request.app["store"]
    name = request.match_info["name"]
    store.agent(name, create=False)
    store.remove_agent(name)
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
    kept = archive_finished_plan(agent, tasks)
    merge_timestamps(agent["tasks"], tasks)
    agent["tasks"] = tasks
    if "goal" in data:
        agent["goal"] = str(data["goal"])
    wake(agent)
    store.event(agent, "plan", str(data.get("message", "")) or
                f"{'new ' if kept else ''}plan with {len(ids)} tasks" + (" (the finished one is under earlier plans)" if kept else ""))
    await store.changed(agent)
    return ok(agent, ids=ids)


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
    wake(agent)
    await store.changed(agent)
    return ok(agent, id=task["id"])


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
        if apply_status(task, data["status"], data.get("note"), bool(data.get("earlier"))):
            store.event(agent, "task", data.get("note") or "", task=task["id"],
                        title=task["title"], status=data["status"])
    elif "note" in data:
        task["note"] = str(data["note"])
        store.event(agent, "note", task["note"], task=task["id"], title=task["title"])
    wake(agent)
    await store.changed(agent)
    return ok(agent)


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
    wake(agent)
    await store.changed(agent)
    return ok(agent)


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
    if level == "question":
        qid = add_question(store, agent, {"text": message, "options": [], "task": data.get("task")})
        await store.changed(agent)
        return ok(agent, id=qid)
    store.event(agent, "log", message, level=level, task=data.get("task"))
    wake(agent)
    await store.changed(agent)
    return ok(agent)


@routes.post("/api/agents/{name}/questions")
async def post_question(request):
    """Ask the person: {"text": "...", "options": ["Yes", "No"], "task": "..."}

    The page shows each option as a button. The answer arrives as a feedback message.
    """
    store = request.app["store"]
    agent = store.agent(request.match_info["name"])
    question = parse_question(await body(request))
    if question["task"] is not None:
        find_task(agent, question["task"])
    qid = add_question(store, agent, question)
    await store.changed(agent)
    return ok(agent, id=qid)


@routes.post("/api/agents/{name}/questions/answered")
async def post_answered(request):
    """The person answered elsewhere (the agent's chat): {"text": "...", "id": "..."}.

    Closes the question without a message to deliver, so its buttons go away and a late
    press cannot send a stale answer. Without id, it closes the only open question.
    """
    store = request.app["store"]
    data = await body(request)
    text = str(data.get("text", "")).strip()
    if not text:
        raise BadRequest("text is required")
    agent = store.agent(request.match_info["name"])
    question = answer_question(agent, data.get("id"))
    if question is None:
        raise BadRequest("give the question id: there is not exactly one open question")
    question.update(answer=text, answered=now(), via="chat")
    wake(agent)
    await store.changed(agent)
    return ok(agent, id=question["id"])


def main_agent_only(agent: dict, what: str) -> None:
    if agent["parent"]:
        raise BadRequest(f"a subagent cannot {what}")


def valid_option(o) -> bool:
    return isinstance(o, str) and bool(o.strip())


def parse_question(data: dict) -> dict:
    text = str(data.get("text", "")).strip()
    if not text:
        raise BadRequest("text is required")
    options = data.get("options") or []
    if not isinstance(options, list) or not all(map(valid_option, options)):
        raise BadRequest("options must be a list of non-empty strings")
    task = data.get("task")
    return {"text": text, "options": [o.strip() for o in options], "task": None if task is None else str(task)}


def add_question(store: Store, agent: dict, question: dict) -> str:
    """question: {"text", "options", "task"} as parse_question returns it."""
    main_agent_only(agent, "ask the person: give the question to the main agent")
    qid = uuid.uuid4().hex[:8]
    text, task = question["text"], question["task"]
    agent["questions"].append({"id": qid, "ts": now(), **question, "answer": None, "answered": None})
    store.event(agent, "log", text, level="question", qid=qid, task=task)
    set_state(agent, "waiting", text)
    return qid


def open_questions(agent: dict) -> list[dict]:
    return [q for q in agent["questions"] if q["answered"] is None]


def set_state(agent: dict, state: str, message: str | None = None) -> None:
    """Change the agent's state, noting when it last changed (state_ts)."""
    if state != agent["state"]:
        agent["state"], agent["state_ts"] = state, now()
    if message is not None:
        agent["message"] = message


AWAKE_FROM = {"idle", "done"}


def wake(agent: dict) -> None:
    """The agent is working again: an agent call that does work moves idle, done and
    waiting to working, so the state never lags behind the activity. Waiting stays while
    a question is open. Setting the state explicitly (PATCH, awd state) still wins."""
    waiting_for_nothing = agent["state"] == "waiting" and not open_questions(agent)
    if agent["state"] in AWAKE_FROM or waiting_for_nothing:
        set_state(agent, "working", "")


@routes.post("/api/agents/{name}/retros")
async def post_retro(request):
    """A retrospective (markdown): how the work went, and feedback. {"text": "..."}"""
    store = request.app["store"]
    text = str((await body(request)).get("text", "")).strip()
    if not text:
        raise BadRequest("text is required")
    agent = store.agent(request.match_info["name"])
    rid = uuid.uuid4().hex[:8]
    agent["retros"].append({"id": rid, "ts": now(), "text": text})
    store.event(agent, "retro", "", rid=rid)
    wake(agent)
    await store.changed(agent)
    return ok(agent, id=rid)


def merge_limits(known: dict | None, sent: dict) -> dict | None:
    """Not every status line has both limits: keep the last known number of the other one."""
    fresh = {key: {**limit, "ts": now()} for key, limit in sent.items()
             if isinstance(limit, dict) and limit.get("used_percentage") is not None}
    return {**(known or {}), **fresh} or None


@routes.post("/api/usage")
async def post_usage(request):
    """Context and limit use from a Claude Code status line (awd statusline).

    {"session_id", "cwd", "project_dir", "model", "context": {used_percentage, ...}, "rate_limits": {...}}
    The 5-hour and 7-day limits are the account's. The context belongs to the agent whose
    awd calls come from the same Claude Code session; failing that, to the most recently
    active agent in the same folder that has not told its session.
    """
    store = request.app["store"]
    data = await body(request)
    store.usage["limits"] = merge_limits(store.usage["limits"], data.get("rate_limits") or {})
    name = agent_of_status(store, data)
    context = data.get("context") or {}
    if name and context.get("used_percentage") is not None:
        store.usage["contexts"][name] = {**context, "model": data.get("model"), "ts": now()}
    await store.broadcast({"type": "usage", "usage": store.usage})
    return web.json_response({"ok": True, "agent": name})


def agent_of_status(store: Store, data: dict) -> str | None:
    """The agent a status line belongs to: by Claude Code session id, else by folder."""
    return agent_of_session(store, data.get("session_id")) or agent_in_folder(store, data)


def agent_of_session(store: Store, session: str | None) -> str | None:
    if not session:
        return None
    named = [(store.cwds.get(name, ("", 0))[1], name) for name, sid in store.claude_sessions.items()
             if sid == session and name in store.agents]
    return max(named)[1] if named else None


def agent_in_folder(store: Store, data: dict) -> str | None:
    """Only agents that did not send a session id: the others are matched exactly."""
    folders = {data.get("cwd"), data.get("project_dir")} - {None}
    unmatched = set(store.agents) - set(store.claude_sessions)
    found = [(seen, name) for name, (cwd, seen) in store.cwds.items() if cwd in folders and name in unmatched]
    return max(found)[1] if found else None


@routes.post("/api/agents/{name}/asks")
async def post_ask(request):
    """The person asks Claude about this agent's work: {"question": "..."}. Answers arrive over /ws."""
    if not ask.claude_path():
        raise web.HTTPNotImplemented(text=json.dumps({"error": "asking needs Claude Code on this machine"}),
                                     content_type="application/json")
    store = request.app["store"]
    question = str((await body(request)).get("question", "")).strip()
    if not question:
        raise BadRequest("question is required")
    agent = store.agent(request.match_info["name"], create=False)
    item = {"id": uuid.uuid4().hex[:8], "ts": now(), "question": question, "answer": None, "status": "thinking"}
    agent["asks"].append(item)
    store.event(agent, "ask", "", kid=item["id"])
    await store.changed(agent)
    task = asyncio.create_task(answer_ask(request.app, agent["name"], item))
    request.app["ask_tasks"].add(task)
    task.add_done_callback(request.app["ask_tasks"].discard)
    return web.json_response({"ok": True, "id": item["id"]})


async def answer_ask(app: web.Application, name: str, item: dict) -> None:
    store = app["store"]
    async with app["ask_slots"]:
        try:
            item.update(answer=await ask.answer(item["question"], store.agents.get(name, {})), status="done")
        except ask.AskError as e:
            item.update(answer=str(e), status="error")
    agent = store.agents.get(name)
    if agent is not None and item in agent["asks"]:  # the tab may have been removed meanwhile
        await store.changed(agent)


@routes.post("/api/agents/{name}/attachments")
async def post_attachment(request):
    """Attach a file: {"name": "icon.svg", "data": "<base64>", "caption": "...", "task": "..."}"""
    store = request.app["store"]
    agent = store.agent(request.match_info["name"])
    att, raw = parse_attachment(await body(request))
    if att["task"] is not None:
        find_task(agent, att["task"])
    store.add_file(agent, att, raw)
    store.event(agent, "attachment", att["caption"], aid=att["id"], task=att["task"])
    wake(agent)
    await store.changed(agent)
    return ok(agent, id=att["id"], url=f"/media/{att['id']}")


def guess_mime(name: str, raw: bytes) -> str:
    """By extension; a file without one (Makefile, LICENSE) is text if it decodes as UTF-8."""
    mime = mimetypes.guess_type(name)[0]
    if mime:
        return mime
    head = raw[:8192]
    try:
        # final=False: a character cut in half at the 8 KB mark is not an error
        if b"\x00" not in head and codecs.getincrementaldecoder("utf-8")().decode(head, final=False) is not None:
            return "text/plain"
    except UnicodeDecodeError:
        pass
    return "application/octet-stream"


def parse_attachment(data: dict) -> tuple[dict, bytes]:
    name = Path(str(data.get("name", ""))).name
    if not name:
        raise BadRequest("name is required")
    try:
        raw = base64.b64decode(str(data.get("data", "")), validate=True)
    except (binascii.Error, ValueError):
        raise BadRequest("data must be base64")
    if len(raw) > MAX_ATTACHMENT:
        raise BadRequest(f"file is larger than {MAX_ATTACHMENT // (1024 * 1024)} MB")
    task = data.get("task")
    att = {"id": uuid.uuid4().hex[:12], "ts": now(), "name": name, "size": len(raw),
           "mime": guess_mime(name, raw),
           "caption": str(data.get("caption") or ""), "task": None if task is None else str(task)}
    return att, raw


def parse_image(name, data) -> tuple[dict, bytes]:
    att, raw = parse_attachment({"name": name or "image", "data": data, "caption": "Sent by the person"})
    for mime, start in IMAGE_TYPES.items():
        if re.match(start, raw, re.DOTALL):
            return {**att, "mime": mime}, raw
    raise BadRequest(f"{att['name']} is not a PNG, JPEG, GIF or WebP image")


def parse_images(sent) -> list[dict]:
    """The images of a message: [{"name", "data": base64, "marked"?: base64, "drawings"?: str}].
    marked is the same image with the person's drawings on it, drawings says what they are."""
    if not isinstance(sent, list) or not all(isinstance(image, dict) for image in sent):
        raise BadRequest("images must be a list of objects")
    if len(sent) > MAX_IMAGES:
        raise BadRequest(f"a message can have at most {MAX_IMAGES} images")
    return [{"image": parse_image(image.get("name"), image.get("data")),
             "marked": parse_image(image.get("name"), image["marked"]) if image.get("marked") else None,
             "drawings": str(image.get("drawings") or "")} for image in sent]


def store_images(store: Store, agent: dict, images: list[dict]) -> list[dict]:
    """Save parsed images; a message refers to them by id."""
    for image in images:
        for file in filter(None, (image["image"], image["marked"])):
            store.add_file(agent, *file)
    return [{"id": image["image"][0]["id"], "marked": image["marked"][0]["id"] if image["marked"] else None,
             "drawings": image["drawings"]} for image in images]


@routes.get("/media/{aid}")
async def get_media(request):
    store = request.app["store"]
    att = store.find_attachment(request.match_info["aid"])
    path = store.media / request.match_info["aid"]
    if not att or not path.exists():
        raise web.HTTPNotFound()
    return web.FileResponse(path, headers={
        "Content-Type": att["mime"],
        "Content-Disposition": f"inline; filename*=UTF-8''{urllib.parse.quote(att['name'])}",
        "Content-Security-Policy": MEDIA_CSP,
        "X-Content-Type-Options": "nosniff",
    })


@routes.get("/api/agents/{name}/feedback")
async def get_feedback(request):
    """Return undelivered user messages and mark them delivered.

    ?wait=N   long-poll up to N seconds (max 600) for at least one message.
    ?peek=1   return them without marking delivered; confirm with POST .../feedback/read
              once they are shown, so a reader that dies in between loses nothing.
    ?watch=1  this is the agent's `awd watch`: a newer watch for the same agent replaces
              it, and it returns {"replaced": true}.
    """
    store = request.app["store"]
    name = request.match_info["name"]
    main_agent_only(store.agent(name), "read messages: they go to the main agent")
    watch_id = uuid.uuid4().hex if request.query.get("watch") in {"1", "true"} else None
    pending = await wait_for_feedback(store, name, parse_wait(request.query.get("wait", 0)), watch_id)
    if pending is None:
        return web.json_response({"messages": [], "replaced": True})
    if pending and request.query.get("peek") not in {"1", "true"}:
        await mark_delivered(store, store.agent(name), pending)
    files = {att["id"]: att for att in store.agent(name)["attachments"]}
    return web.json_response({"messages": [message_out(f, files) for f in pending]})


@routes.post("/api/agents/{name}/feedback/read")
async def confirm_feedback(request):
    """Mark messages the agent has shown as read: {"ids": [...]}"""
    store = request.app["store"]
    agent = store.agent(request.match_info["name"], create=False)
    ids = set((await body(request)).get("ids") or [])
    shown = [f for f in agent["feedback"] if f["id"] in ids and not f["delivered"]]
    if shown:
        await mark_delivered(store, agent, shown)
    return ok(agent)


def message_out(f: dict, files: dict) -> dict:
    out = {"id": f["id"], "ts": f["ts"], "text": f["text"]}
    if f.get("question"):
        out["re"] = f["question"]
    if f["images"]:
        out["images"] = [{"drawings": image["drawings"], **file_out(files[image["id"]]),
                          "marked": file_out(files[image["marked"]]) if image["marked"] else None}
                         for image in f["images"]]
    return out


def file_out(att: dict) -> dict:
    """Where to get an image, and a file name an agent's tools recognize as one."""
    return {"url": f"/media/{att['id']}", "file": att["id"] + IMAGE_SUFFIX[att["mime"]]}


def parse_wait(value) -> float:
    try:
        return min(max(float(value), 0), 600)
    except ValueError:
        raise BadRequest("wait must be a number")


async def wait_for_feedback(store: Store, name: str, wait: float, watch_id: str | None = None) -> list[dict] | None:
    """Return undelivered messages, waiting up to `wait` seconds for the first one.

    With a watch_id, this is the agent's watch: it takes over from an older one (which
    then returns None) and returns None itself if a newer one takes over.
    """
    if watch_id:
        store.watchers[name] = watch_id
        store.signal(name).set()  # wake the older watch so it sees it was replaced
    try:
        return await wait_loop(store, name, wait, watch_id)
    finally:
        if watch_id and store.watchers.get(name) == watch_id:
            del store.watchers[name]


def undelivered(store: Store, name: str) -> list[dict]:
    # Re-read the agent each time: it may have been deleted and re-created while waiting.
    return [f for f in store.agent(name)["feedback"] if not f["delivered"]]


async def wait_loop(store: Store, name: str, wait: float, watch_id: str | None) -> list[dict] | None:
    deadline = time.monotonic() + wait
    while True:
        if watch_id and store.watchers.get(name) != watch_id:
            return None  # a newer watch took over
        pending, remaining = undelivered(store, name), deadline - time.monotonic()
        done = remaining <= 0 or store.closing  # closing: the server is shutting down
        if pending or done:
            return pending
        await sleep_until_signal(store.signal(name), remaining)


async def sleep_until_signal(signal: asyncio.Event, timeout: float) -> None:
    signal.clear()
    try:
        await asyncio.wait_for(signal.wait(), timeout)
    except asyncio.TimeoutError:
        pass


async def mark_delivered(store: Store, agent: dict, pending: list[dict]) -> None:
    for f in pending:
        f["delivered"] = now()
    store.event(agent, "delivered", f"{len(pending)} message(s) read by agent")
    wake(agent)
    await store.changed(agent)


@routes.post("/api/agents/{name}/feedback")
async def post_feedback(request):
    """Send a message to the agent (the page sends those without images over the WebSocket)."""
    data = await body(request)
    await add_feedback(request.app["store"], request.match_info["name"], data)
    return web.json_response({"ok": True})


def answer_question(agent: dict, reply_to) -> dict | None:
    """Mark the question answered. A free reply answers the only open question, if there
    is one; reply_to=False says the message is no answer."""
    if reply_to is False:
        return None
    pending = open_questions(agent)
    if reply_to is None:
        return pending[0] if len(pending) == 1 else None
    for q in pending:
        if q["id"] == reply_to:
            return q
    raise BadRequest(f"no open question {reply_to!r}")


# How much the agent reports, picked on the page. AGENT_PROMPT.md says more about each.
DETAIL_LEVELS = {
    "brief": "Report little: top-level tasks only, a log line only for decisions, problems and "
             "the result, and short chat replies.",
    "normal": "Report as usual.",
    "full": "Report a lot: subtasks for each step, findings, commands and their results, the "
            "reasons for your choices, and fuller chat replies.",
}


async def set_detail(store: Store, name: str, level: str) -> None:
    """The person picks how much the agent reports; the agent hears it as a message."""
    if level not in DETAIL_LEVELS:
        raise BadRequest(f"detail must be one of {', '.join(DETAIL_LEVELS)}")
    agent = store.agent(name)
    if agent.get("detail", "normal") == level:
        return
    agent["detail"] = level
    await deliver(store, agent, {"text": f"Detail: {level}. {DETAIL_LEVELS[level]}", "images": []}, None)


@routes.post("/api/agents/{name}/detail")
async def post_detail(request):
    """(Page) How much the agent reports: {"detail": "brief|normal|full"}."""
    data = await body(request)
    await set_detail(request.app["store"], request.match_info["name"], str(data.get("detail", "")))
    return web.json_response({"ok": True})


async def add_feedback(store: Store, name: str, data: dict) -> None:
    """data: {"text", "reply_to"?: question id, false for none, "images"?: see parse_images}"""
    text = str(data.get("text", "")).strip()
    images = parse_images(data.get("images") or [])
    if images and not text:
        text = "(image)" if len(images) == 1 else f"({len(images)} images)"
    if not text:
        raise BadRequest("text is required")
    agent = store.agent(name)
    main_agent_only(agent, "get messages: send them to the main agent")
    question = answer_question(agent, data.get("reply_to"))
    await deliver(store, agent, {"text": text, "images": store_images(store, agent, images)}, question)


async def deliver(store: Store, agent: dict, message: dict, question: dict | None) -> None:
    """Queue a message for the agent and wake its reader; it answers question, if given."""
    name = agent["name"]
    fid, text = uuid.uuid4().hex[:8], message["text"]
    agent["feedback"].append({"id": fid, "ts": now(), **message, "delivered": None,
                              "question": question["text"] if question else None})
    store.event(agent, "feedback", text, fid=fid, qid=question["id"] if question else None)
    if question:
        question.update(answer=text, answered=now())
        if not open_questions(agent) and agent["state"] == "waiting":
            set_state(agent, "working", "")
    store.signal(name).set()
    await store.changed(agent)


@routes.get("/ws")
async def websocket(request):
    store: Store = request.app["store"]
    ws = web.WebSocketResponse(heartbeat=30)
    await ws.prepare(request)
    store.clients.add(ws)
    await ws.send_json({"type": "snapshot", "agents": store.agents, "features": {"ask": bool(ask.claude_path())},
                        "usage": store.usage})
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            try:
                data = json.loads(msg.data)
                if data.get("type") == "feedback":
                    await add_feedback(store, str(data["agent"]), data)
                elif data.get("type") == "detail":
                    await set_detail(store, str(data["agent"]), str(data.get("detail", "")))
                elif data.get("type") == "delete":
                    name = str(data["agent"])
                    if store.remove_agent(name):
                        await store.broadcast({"type": "removed", "name": name})
            except (json.JSONDecodeError, KeyError, web.HTTPException) as e:
                await ws.send_json({"type": "error", "error": str(e)})
    finally:
        store.clients.discard(ws)
    return ws


def can_use(agent: dict, token: str) -> bool:
    owner = agent.get("session")
    if owner in (None, token) or agent["state"] in {"done", "error"}:
        return True
    return now() - agent.get("seen", 0) > TAKEOVER_AFTER


def guarded_call(request) -> tuple[str, str] | None:
    """(token, agent name) for an agent call that must own its name, else None."""
    token, name = request.headers.get(SESSION_HEADER), request.match_info.get("name")
    if not token or not name:
        return None
    if not request.path.startswith("/api/agents/"):
        return None
    reads_only = request.method == "GET" and not request.path.endswith("/feedback")
    return None if reads_only else (token, name)


def refuse(agent: dict, name: str) -> web.HTTPConflict:
    minutes = round((now() - agent.get("seen", 0)) / 60)
    when = "just now" if minutes < 1 else f"{minutes} min ago"
    return web.HTTPConflict(text=json.dumps({"error": (
        f"the name {name!r} is used by another agent (active {when}). "
        "Pick a different name for --agent and use it from now on.")}), content_type="application/json")


async def claim(store: Store, agent: dict, token: str) -> None:
    """Record the session that uses the name; a takeover makes the tab active again."""
    took_over = agent.get("session") is not None
    agent["session"], agent["seen"] = token, now()
    if took_over and agent["state"] in {"done", "error"}:
        set_state(agent, "working")  # the new owner is active: protect the name again
        store.event(agent, "state", "a new agent session took over this name", state="working")
        await store.changed(agent)
    store.save()


@web.middleware
async def remember_cwd(request, handler):
    """awd sends the folder it runs in and its Claude Code session id, if any: a status
    line from that session (or, without one, from that folder) is this agent's."""
    cwd, name = request.headers.get("X-AWD-Cwd"), request.match_info.get("name")
    if PARENT_HEADER in request.headers:  # the status line is the main agent's
        return await handler(request)
    if cwd and name:
        request.app["store"].cwds[name] = (cwd, now())
    claude_session = request.headers.get("X-AWD-Claude-Session")
    if claude_session and name:
        request.app["store"].claude_sessions[name] = claude_session
    return await handler(request)


def should_claim(agent: dict | None, token: str, owner: str | None) -> bool:
    """After a call: record its session as the name's user, unless it already is, or
    another session took the name while the call ran (a long-poll that started before a
    takeover must not take the name back when it ends)."""
    if agent is None:
        return False
    current = agent.get("session")
    return current != token and current in (owner, None)


@web.middleware
async def session_guard(request, handler):
    """Refuse an agent name that another live session uses; record who uses it."""
    call_info = guarded_call(request)
    if call_info is None:
        return await handler(request)
    token, name = call_info
    store = request.app["store"]
    agent = store.agents.get(name)
    owner = agent.get("session") if agent is not None else None
    if agent is not None:
        if not can_use(agent, token):
            raise refuse(agent, name)
        agent["seen"] = now()  # before the handler: a long-poll counts as being alive
    response = await handler(request)
    agent = store.agents.get(name)
    if should_claim(agent, token, owner):
        await claim(store, agent, token)
    return response


@web.middleware
async def subagent_guard(request, handler):
    """Tie a subagent to the agent it works for. Whoever may use the main agent's name may
    use its subagents' names."""
    parent, name = urllib.parse.unquote(request.headers.get(PARENT_HEADER, "")), request.match_info.get("name")
    if parent and name:
        store, token = request.app["store"], request.headers.get(SESSION_HEADER, "")
        main = store.agents.get(parent)
        if main is None or main["parent"]:
            raise BadRequest(f"no main agent {parent!r}: it must report before its subagents do")
        if not can_use(main, token):
            raise refuse(main, parent)
        main["seen"] = now()  # it is alive while its subagents work
        await attach_subagent(store, main, name)
        store.agents[name]["session"] = token or None
    return await handler(request)


async def attach_subagent(store: Store, main: dict, name: str) -> None:
    if name not in store.agents:
        subs = store.subagents(main["name"])
        finished = sorted((s for s in subs if s["state"] in {"done", "error"}), key=lambda s: s["updated"])
        for old in finished[:max(0, len(subs) + 1 - MAX_SUBAGENTS)]:
            store.remove_agent(old["name"])
            await store.broadcast({"type": "removed", "name": old["name"]})
        store.agent(name)["parent"] = main["name"]
    if store.agents[name]["parent"] != main["name"]:
        raise BadRequest(f"the name {name!r} is used by an agent that is not a subagent of {main['name']!r}")


def place_awd(copy: Path | None, url: str) -> Path:
    """The awd.py that agents are told to run: ours, or a fresh copy at a path that stays
    when this folder goes away (the Mac app may be moved, or run from a temporary one).
    The awd-url file next to the copy is its default server, whatever port we run on."""
    source = ROOT / "awd.py"
    if copy is None:
        return source
    copy = copy.absolute()
    tmp = copy.with_suffix(".tmp")
    try:
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, tmp)
        os.replace(tmp, copy)  # atomic: an agent may be starting the old copy right now
        copy.with_name("awd-url").write_text(url)
    except OSError as e:
        print(f"Could not copy awd.py to {copy}: {e}", flush=True)
        return source
    return copy


def make_app(state_path: Path, allow_hosts=()) -> web.Application:
    app = web.Application(client_max_size=MAX_BODY,
                          middlewares=[site_guard, remember_cwd, subagent_guard, session_guard])
    app["hosts"] = own_hosts(allow_hosts)
    app["awd"] = ROOT / "awd.py"
    app["store"] = Store(state_path)
    app["ask_tasks"] = set()
    app["ask_slots"] = asyncio.Semaphore(2)  # Claude Code processes at once
    app.add_routes(routes)
    app.router.add_static("/static", STATIC)

    async def close_clients(app):
        store = app["store"]
        # Wake agents' long-polls so they return now, instead of holding shutdown for minutes.
        store.closing = True
        for signal in store.feedback_signals.values():
            signal.set()
        for ws in list(store.clients):
            await ws.close()
        for task in list(app["ask_tasks"]):
            task.cancel()

    app.on_shutdown.append(close_clients)
    return app


def lock_state(path: Path):
    """Take the state file for this server, until the returned file is closed (at exit).
    Each server writes the whole file, so two on one file would undo each other's changes."""
    if fcntl is None:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = open(path.with_name(path.name + ".lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit(f"Another Agent Work Display server is using {path}. Stop it, or pass another --state.")
    return lock


def local_url(host: str, port: int) -> str:
    local = "127.0.0.1" if host in {"0.0.0.0", "::", ""} else host
    return f"http://{local}:{port}"


def startup_message(url: str) -> str:
    return f"""Agent Work Display on {url}/

To connect an agent, give it this line:

  Run curl -s "{url}/instructions" and follow those instructions while you work.

Each fetch of the instructions starts a new agent session. The agent picks a short
name for its tab, and the server refuses a name that another active agent uses, so
every agent gets its own tab.
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default=os.environ.get("AWD_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("AWD_PORT", 8765)))
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE, help="JSON file for persisted state")
    parser.add_argument("--allow-host", action="append", default=[], metavar="NAME",
                        help="also answer to this host name (IP addresses, localhost and this machine's name always work)")
    parser.add_argument("--awd-copy", type=Path, metavar="PATH",
                        help="copy awd.py here at start and point agents at the copy")
    args = parser.parse_args()
    lock = lock_state(args.state)
    url = local_url(args.host, args.port)
    print(startup_message(url), flush=True)
    claude = ask.claude_path()
    print("Asking Claude about an agent's work: " + (f"on (with {claude})" if claude
          else "off (Claude Code was not found)") + "\n", flush=True)
    app = make_app(args.state, [args.host, *args.allow_host])
    app["awd"] = place_awd(args.awd_copy, url)
    app["lock"] = lock
    web.run_app(app, host=args.host, port=args.port, print=None, shutdown_timeout=5)


if __name__ == "__main__":
    main()
