#!/usr/bin/env python3
"""awd: report agent work to the Agent Work Display server.

Standard library only, so any agent can run it with any Python 3.8+.

Environment:
  AWD_URL    server URL (default http://127.0.0.1:8765, or pass --url URL)
  AWD_AGENT  agent name / tab (or pass --agent NAME)

Examples:
  awd.py plan "Read the code" "Write the fix" "Run tests" --goal "Fix login bug"
  awd.py plan --file plan.json          # {"goal": ..., "tasks": [{"title": ..., "status": ..., "subtasks": [...]}]}
  awd.py add "Update docs" --parent 2
  awd.py start 1
  awd.py done 1 -m "found it in auth.py"
  awd.py done 2.1 2.2 2.3               # several tasks in one call
  awd.py done 1 2 --earlier             # finished before reporting started (no times)
  awd.py fail 3 -m "2 tests fail"
  awd.py log "Tests are slow, running only unit tests" --level warn
  awd.py ask "Commit and push?" --options "Yes" "Commit only" "No"
  awd.py ask "Use approach A or B?" --options A B --wait 300
  awd.py attach static/favicon.svg -m "New favicon" --task 2
  awd.py log - < diagram.md             # multi-line text; ```mermaid blocks render as diagrams
  awd.py feedback
  awd.py watch                          # in the background: exits with the next message
  awd.py retro - < retro.md             # when asked: how the work went, and feedback
  awd.py state done "All finished"

Every call prints "ok", and a NOTE when the person has sent messages you have not read.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


SERVER = os.environ.get("AWD_URL", "http://127.0.0.1:8765")
SESSION = os.environ.get("AWD_SESSION", "")


class AwdError(Exception):
    """A failed call. unreachable=True when the server could not be reached at all."""

    def __init__(self, message: str, unreachable: bool = False):
        super().__init__(message)
        self.unreachable = unreachable


def call(method: str, path: str, data: dict | None = None, timeout: float = 30) -> dict:
    url = SERVER.rstrip("/") + path
    payload = json.dumps(data).encode() if data is not None else None
    headers = {"Content-Type": "application/json"}
    if SESSION:
        headers["X-AWD-Session"] = SESSION
    req = urllib.request.Request(url, data=payload, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")
        try:
            detail = json.loads(detail)["error"]
        except (ValueError, KeyError, TypeError):
            pass
        raise AwdError(f"awd: {detail}" if e.code == 409 else f"awd: {method} {path} -> {e.code}: {detail}")
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
        raise AwdError(f"awd: cannot reach {url}: {getattr(e, 'reason', e)} (is the server running?)", unreachable=True)


def text_arg(value):
    """'-' reads the text from stdin, for multi-line notes such as mermaid diagrams."""
    return sys.stdin.read().rstrip("\n") if value == "-" else value


def clock(ts: float) -> str:
    return time.strftime("%H:%M:%S", time.localtime(ts))


def report(result: dict) -> None:
    """Confirm the call, and point out unread messages from the person."""
    print("ok")
    n = result.get("unread", 0)
    if n:
        print(f"NOTE: {n} unread message(s) from the person. Read them now with: awd feedback")


def print_messages(result: dict) -> int:
    msgs = result.get("messages", [])
    for m in msgs:
        re = f' (re: "{m["re"]}")' if m.get("re") else ""
        print(f"USER {clock(m['ts'])}{re}: {m['text']}")
    if not msgs:
        print("(no feedback)")
    return 0


def task_path(base: str, tid: str) -> str:
    return f"{base}/tasks/{urllib.parse.quote(tid, safe='')}"


def cmd_plan(a, base):
    if a.file:
        data = json.load(sys.stdin if a.file == "-" else open(a.file))
    else:
        data = {"tasks": a.titles}
    if a.goal:
        data["goal"] = a.goal
    r = call("PUT", base + "/plan", data)
    print("task ids:", " ".join(r["ids"]))
    report(r)


def cmd_add(a, base):
    data = {"title": a.title, "parent": a.parent, "id": a.id}
    r = call("POST", base + "/tasks", {k: v for k, v in data.items() if v})
    print("task id:", r["id"])
    report(r)


def cmd_status(a, base):
    data = {"status": a.status, "earlier": a.earlier}
    if a.note is not None:
        data["note"] = text_arg(a.note)
    r = {}
    for tid in a.ids:
        r = call("PATCH", task_path(base, tid), data)
    report(r)


def cmd_note(a, base):
    report(call("PATCH", task_path(base, a.id), {"note": text_arg(a.note)}))


def cmd_log(a, base):
    report(call("POST", base + "/log", {"message": text_arg(a.message), "level": a.level, "task": a.task}))


def cmd_state(a, base):
    report(call("PATCH", base, {"state": a.state, "message": a.message}))


def wait_feedback(base, wait):
    return call("GET", f"{base}/feedback?wait={wait}", timeout=wait + 15)


def cmd_ask(a, base):
    r = call("POST", base + "/questions", {"text": a.question, "options": a.options, "task": a.task})
    if not a.wait:
        report(r)
        print("The question is on the page. The answer arrives with your next awd call.")
        return 0
    return print_messages(wait_feedback(base, a.wait))


def cmd_feedback(a, base):
    return print_messages(wait_feedback(base, a.wait))


def cmd_watch(a, base):
    """Block until the person sends a message, print it, and exit. Meant to run as a
    background command: the agent is told when it exits. Survives server restarts."""
    deadline = time.monotonic() + a.timeout if a.timeout else None
    while deadline is None or time.monotonic() < deadline:
        wait = 600 if deadline is None else max(1, min(600, deadline - time.monotonic()))
        try:
            r = wait_feedback(base, wait)
        except AwdError as e:
            if not e.unreachable:
                raise
            time.sleep(10)  # server down or restarting: try again
            continue
        if r.get("messages"):
            return print_messages(r)
    print("(no feedback)")
    return 0


def cmd_retro(a, base):
    report(call("POST", base + "/retros", {"text": text_arg(a.text)}))


def cmd_show(a, base):
    print(json.dumps(call("GET", base), indent=2))


def cmd_attach(a, base):
    r = {}
    for path in a.files:
        try:
            with open(path, "rb") as f:
                data = base64.b64encode(f.read()).decode()
        except OSError as e:
            sys.exit(f"awd: cannot read {path}: {e.strerror}")
        r = call("POST", base + "/attachments", {"name": os.path.basename(path), "data": data,
                                                 "caption": text_arg(a.note) if a.note else "", "task": a.task})
        print(f"{path}: {SERVER.rstrip('/')}{r['url']}")
    report(r)


def cmd_remove(a, base):
    report(call("DELETE", base))


STATUS_COMMANDS = [("start", "in_progress"), ("done", "done"), ("fail", "failed"),
                   ("skip", "skipped"), ("block", "blocked"), ("reset", "pending")]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="awd", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--agent", default=os.environ.get("AWD_AGENT"), help="agent name (default $AWD_AGENT)")
    p.add_argument("--url", default=SERVER, help="server URL (default $AWD_URL or http://127.0.0.1:8765)")
    p.add_argument("--session", default=SESSION, help="agent session token from the served instructions (default $AWD_SESSION)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("plan", help="replace the task list")
    s.add_argument("titles", nargs="*", help="top-level task titles")
    s.add_argument("--file", help="JSON file with {goal, tasks} ('-' for stdin)")
    s.add_argument("--goal")
    s.set_defaults(func=cmd_plan)

    s = sub.add_parser("add", help="add a task")
    s.add_argument("title")
    s.add_argument("--parent", help="id of the parent task")
    s.add_argument("--id")
    s.set_defaults(func=cmd_add)

    for name, status in STATUS_COMMANDS:
        s = sub.add_parser(name, help=f"mark one or more tasks {status}")
        s.add_argument("ids", nargs="+", metavar="id")
        s.add_argument("-m", "--note", help="short note shown under the task ('-' reads stdin)")
        s.add_argument("--earlier", action="store_true", help="it happened before reporting started (no times)")
        s.set_defaults(func=cmd_status, status=status)

    s = sub.add_parser("note", help="set a task's note")
    s.add_argument("id")
    s.add_argument("note")
    s.set_defaults(func=cmd_note)

    s = sub.add_parser("log", help="add an activity line (markdown code blocks and mermaid diagrams render)")
    s.add_argument("message", help="the text, or '-' to read it from stdin")
    s.add_argument("--level", default="info", choices=["info", "success", "warn", "error", "question"])
    s.add_argument("--task")
    s.set_defaults(func=cmd_log)

    s = sub.add_parser("state", help="set the agent state")
    s.add_argument("state", choices=["working", "idle", "waiting", "done", "error"])
    s.add_argument("message", nargs="?", default="")
    s.set_defaults(func=cmd_state)

    s = sub.add_parser("ask", help="ask the person a question, with ready-made answers as buttons")
    s.add_argument("question")
    s.add_argument("--options", nargs="+", default=[], metavar="ANSWER", help="answers shown as buttons")
    s.add_argument("--task", help="task id the question belongs to (shown next to it)")
    s.add_argument("--wait", type=float, default=0,
                   help="block up to N seconds for the answer (default: return at once)")
    s.set_defaults(func=cmd_ask)

    s = sub.add_parser("feedback", help="read messages the user sent from the page")
    s.add_argument("--wait", type=float, default=0, help="long-poll up to N seconds")
    s.set_defaults(func=cmd_feedback)

    s = sub.add_parser("attach", help="show files on the page: images preview, text shows its start")
    s.add_argument("files", nargs="+", metavar="file")
    s.add_argument("-m", "--note", help="caption ('-' reads stdin)")
    s.add_argument("--task", help="task id the files belong to")
    s.set_defaults(func=cmd_attach)

    s = sub.add_parser("retro", help="post a retrospective: how the work went, and your feedback (markdown)")
    s.add_argument("text", help="the text, or '-' to read it from stdin")
    s.set_defaults(func=cmd_retro)

    s = sub.add_parser("watch", help="wait until the person sends a message, print it, exit (run it in the background)")
    s.add_argument("--timeout", type=float, default=0, help="give up after N seconds (default: wait forever)")
    s.set_defaults(func=cmd_watch)

    sub.add_parser("show", help="print the agent's state as JSON").set_defaults(func=cmd_show)
    sub.add_parser("remove", help="remove the agent's tab").set_defaults(func=cmd_remove)
    return p


def main(argv=None) -> int:
    p = build_parser()
    a = p.parse_args(argv)
    if not a.agent:
        p.error("set AWD_AGENT or pass --agent NAME")
    global SERVER, SESSION
    SERVER, SESSION = a.url, a.session
    base = "/api/agents/" + urllib.parse.quote(a.agent, safe="")
    try:
        return a.func(a, base) or 0
    except AwdError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    sys.exit(main())
