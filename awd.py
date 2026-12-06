#!/usr/bin/env python3
"""awd: report agent work to the Agent Work Display server.

Standard library only, so any agent can run it with any Python 3.8+.

Environment:
  AWD_URL    server URL (default http://127.0.0.1:8765, or pass --url URL)
  AWD_AGENT  agent name / tab (or pass --agent NAME)

Examples:
  awd.py plan "Read the code" "Write the fix" "Run tests" --goal "Fix login bug"
  awd.py plan --file plan.json          # {"goal": ..., "tasks": [{"title": ..., "subtasks": [...]}]}
  awd.py add "Update docs" --parent 2
  awd.py start 1
  awd.py done 1 "found it in auth.py"
  awd.py fail 3 "2 tests fail"
  awd.py log "Tests are slow, running only unit tests" --level warn
  awd.py ask "Use approach A or B?" --wait 300
  awd.py feedback --wait 0
  awd.py state done "All finished"
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


SERVER = os.environ.get("AWD_URL", "http://127.0.0.1:8765")


def call(method: str, path: str, data: dict | None = None, timeout: float = 30) -> dict:
    url = SERVER.rstrip("/") + path
    payload = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=payload, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")
        sys.exit(f"awd: {method} {path} -> {e.code}: {detail}")
    except urllib.error.URLError as e:
        sys.exit(f"awd: cannot reach {url}: {e.reason} (is the server running?)")


def print_messages(result: dict) -> int:
    msgs = result.get("messages", [])
    for m in msgs:
        print(f"USER: {m['text']}")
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
    print("task ids:", " ".join(call("PUT", base + "/plan", data)["ids"]))


def cmd_add(a, base):
    data = {"title": a.title, "parent": a.parent, "id": a.id}
    print(call("POST", base + "/tasks", {k: v for k, v in data.items() if v})["id"])


def cmd_status(a, base):
    data = {"status": a.status}
    if a.note is not None:
        data["note"] = a.note
    call("PATCH", task_path(base, a.id), data)


def cmd_note(a, base):
    call("PATCH", task_path(base, a.id), {"note": a.note})


def cmd_log(a, base):
    call("POST", base + "/log", {"message": a.message, "level": a.level, "task": a.task})


def cmd_state(a, base):
    call("PATCH", base, {"state": a.state, "message": a.message})


def wait_feedback(base, wait):
    return call("GET", f"{base}/feedback?wait={wait}", timeout=wait + 15)


def cmd_ask(a, base):
    call("POST", base + "/log", {"message": a.question, "level": "question"})
    r = wait_feedback(base, a.wait)
    if r.get("messages"):
        call("PATCH", base, {"state": "working", "message": ""})
    return print_messages(r)


def cmd_feedback(a, base):
    return print_messages(wait_feedback(base, a.wait))


def cmd_show(a, base):
    print(json.dumps(call("GET", base), indent=2))


def cmd_remove(a, base):
    call("DELETE", base)


STATUS_COMMANDS = [("start", "in_progress"), ("done", "done"), ("fail", "failed"),
                   ("skip", "skipped"), ("block", "blocked"), ("reset", "pending")]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="awd", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--agent", default=os.environ.get("AWD_AGENT"), help="agent name (default $AWD_AGENT)")
    p.add_argument("--url", default=SERVER, help="server URL (default $AWD_URL or http://127.0.0.1:8765)")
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
        s = sub.add_parser(name, help=f"mark a task {status}")
        s.add_argument("id")
        s.add_argument("note", nargs="?")
        s.set_defaults(func=cmd_status, status=status)

    s = sub.add_parser("note", help="set a task's note")
    s.add_argument("id")
    s.add_argument("note")
    s.set_defaults(func=cmd_note)

    s = sub.add_parser("log", help="add an activity line")
    s.add_argument("message")
    s.add_argument("--level", default="info", choices=["info", "success", "warn", "error", "question"])
    s.add_argument("--task")
    s.set_defaults(func=cmd_log)

    s = sub.add_parser("state", help="set the agent state")
    s.add_argument("state", choices=["working", "idle", "waiting", "done", "error"])
    s.add_argument("message", nargs="?", default="")
    s.set_defaults(func=cmd_state)

    s = sub.add_parser("ask", help="ask the user a question and wait for the answer")
    s.add_argument("question")
    s.add_argument("--wait", type=float, default=300, help="seconds to wait (default 300)")
    s.set_defaults(func=cmd_ask)

    s = sub.add_parser("feedback", help="read messages the user sent from the page")
    s.add_argument("--wait", type=float, default=0, help="long-poll up to N seconds")
    s.set_defaults(func=cmd_feedback)

    sub.add_parser("show", help="print the agent's state as JSON").set_defaults(func=cmd_show)
    sub.add_parser("remove", help="remove the agent's tab").set_defaults(func=cmd_remove)
    return p


def main(argv=None) -> int:
    p = build_parser()
    a = p.parse_args(argv)
    if not a.agent:
        p.error("set AWD_AGENT or pass --agent NAME")
    global SERVER
    SERVER = a.url
    base = "/api/agents/" + urllib.parse.quote(a.agent, safe="")
    return a.func(a, base) or 0


if __name__ == "__main__":
    sys.exit(main())
