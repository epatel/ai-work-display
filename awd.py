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
  awd.py answered "Yes"                 # they answered in the chat: close the page question
  awd.py attach static/favicon.svg -m "New favicon" --task 2
  awd.py log - < diagram.md             # multi-line text; ```mermaid blocks render as diagrams
  awd.py feedback
  awd.py watch                          # in the background: exits with the next message
  awd.py retro - < retro.md             # when asked: how the work went, and feedback
  awd.py statusline [--then CMD]        # as Claude Code's statusLine: limits on the page
  awd.py state done "All finished"
  awd.py --sub tests plan "Run the tests"   # a subagent of --agent, inside its tab; it can only report

Every call prints "ok", and a NOTE when the person has sent messages you have not read.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request




SERVER = None  # --url


def server_url() -> str:
    """--url, else the server that put this copy here (it keeps its address in the awd-url
    file next to it, see server.py --awd-copy), else $AWD_URL, else the usual port. Read
    on every call: the server may come back on another port while awd watch waits."""
    if SERVER:
        return SERVER.rstrip("/")
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "awd-url")) as f:
            return f.read().strip()
    except OSError:
        return os.environ.get("AWD_URL", "http://127.0.0.1:8765").rstrip("/")


SESSION = os.environ.get("AWD_SESSION", "")
PARENT = None  # with --sub: the agent this subagent works for


class AwdError(Exception):
    """A failed call. unreachable=True when the server could not be reached at all."""

    def __init__(self, message: str, unreachable: bool = False, status: int = 0):
        super().__init__(message)
        self.unreachable = unreachable
        self.status = status


def call_headers() -> dict:
    """Who is calling."""
    headers = {"Content-Type": "application/json", "X-AWD-Cwd": os.getcwd()}  # matches the status line's folder
    if SESSION:
        headers["X-AWD-Session"] = SESSION
    if PARENT:
        headers["X-AWD-Parent"] = urllib.parse.quote(PARENT, safe="")
    if os.environ.get("CLAUDE_CODE_SESSION_ID"):  # matches the status line's session_id
        headers["X-AWD-Claude-Session"] = os.environ["CLAUDE_CODE_SESSION_ID"]
    return headers


def call(method: str, path: str, data: dict | None = None, timeout: float = 30) -> dict:
    url = server_url() + path
    payload = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=payload, method=method, headers=call_headers())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")
        try:
            detail = json.loads(detail)["error"]
        except (ValueError, KeyError, TypeError):
            pass
        raise AwdError(f"awd: {detail}" if e.code == 409 else f"awd: {method} {path} -> {e.code}: {detail}",
                       status=e.code)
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


def print_messages(result: dict, base: str) -> int:
    """Print the messages, then confirm them: only confirmed messages count as read, so
    if this process dies before printing, the next awd call gets them again."""
    msgs = result.get("messages", [])
    for m in msgs:
        re = f' (re: "{m["re"]}")' if m.get("re") else ""
        print(f"USER {clock(m['ts'])}{re}: {m['text']}")
        print_images(m.get("images") or [])
    if not msgs:
        print("(no feedback)")
        return 0
    sys.stdout.flush()
    confirm(base, [m["id"] for m in msgs])
    return 0


def print_images(images: list) -> None:
    """Save the images of a message as files, which an agent can open, and say where."""
    if not images:
        return
    folder = tempfile.mkdtemp(prefix="awd-")
    for image in images:
        marked = image.get("marked")
        if marked:
            drawings = f": {image['drawings']}" if image.get("drawings") else ""
            print(f"  IMAGE {save_image(marked, folder)} (the person drew on it{drawings})")
            print(f"  SAME IMAGE WITHOUT THE DRAWINGS {save_image(image, folder)}")
        else:
            print(f"  IMAGE {save_image(image, folder)}")
    print("  Open the image files before you act on this message.")


def save_image(image: dict, folder: str) -> str:
    """The path of the saved image, or its address if it cannot be saved."""
    url, path = server_url() + image["url"], os.path.join(folder, os.path.basename(image["file"]))
    try:
        with urllib.request.urlopen(url, timeout=30) as resp, open(path, "wb") as f:
            f.write(resp.read())
        return path
    except OSError:  # URLError is one too
        return url


def confirm(base: str, ids: list) -> None:
    try:
        call("POST", base + "/feedback/read", {"ids": ids})
    except AwdError as e:
        if e.status == 404 and "no agent" not in str(e):  # a server from before confirmations
            call("GET", base + "/feedback")              # marks them read the old way
        # otherwise not confirmed: they come again with the next call, better than lost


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


def wait_feedback(base, wait, watch=False):
    query = f"wait={wait}&peek=1" + ("&watch=1" if watch else "")
    return call("GET", f"{base}/feedback?{query}", timeout=wait + 15)


def cmd_ask(a, base):
    r = call("POST", base + "/questions", {"text": a.question, "options": a.options, "task": a.task})
    if not a.wait:
        report(r)
        print(f"question id: {r['id']}")
        print("The question is on the page. The answer arrives with your next awd call.")
        print("If the person answers in your chat instead: awd answered \"<their answer>\"")
        return 0
    return print_messages(wait_feedback(base, a.wait), base)


def cmd_answered(a, base):
    """The person answered in the chat: close the page question so its buttons go away."""
    data = {"text": text_arg(a.answer)}
    if a.id:
        data["id"] = a.id
    report(call("POST", base + "/questions/answered", data))
    return 0


def cmd_feedback(a, base):
    return print_messages(wait_feedback(base, a.wait), base)


def cmd_watch(a, base):
    """Block until the person sends a message, print it, and exit. Meant to run as a
    background command: the agent is told when it exits. Survives server restarts."""
    deadline = time.monotonic() + a.timeout if a.timeout else None
    while deadline is None or time.monotonic() < deadline:
        wait = 600 if deadline is None else max(1, min(600, deadline - time.monotonic()))
        try:
            r = wait_feedback(base, wait, watch=True)
        except AwdError as e:
            if not e.unreachable:
                raise
            time.sleep(10)  # server down or restarting: try again
            continue
        if r.get("replaced"):
            print("(stopped: a newer awd watch for this agent took over)")
            return 3
        if r.get("messages"):
            return print_messages(r, base)
    print("(no feedback)")
    return 0


def cmd_retro(a, base):
    report(call("POST", base + "/retros", {"text": text_arg(a.text)}))


def usage_of(status: dict) -> dict:
    """The parts of Claude Code's status line JSON the page shows."""
    ctx = status.get("context_window") or {}
    workspace = status.get("workspace") or {}
    return {
        "session_id": status.get("session_id"),
        "cwd": workspace.get("current_dir") or status.get("cwd"),
        "project_dir": workspace.get("project_dir"),
        "model": (status.get("model") or {}).get("display_name"),
        "context": {k: ctx.get(k) for k in ("used_percentage", "total_input_tokens", "context_window_size")},
        "rate_limits": status.get("rate_limits") or {},
    }


def short_status(usage: dict) -> str:
    limits = usage["rate_limits"]
    parts = [f"ctx {usage['context']['used_percentage']:.0f}%"] if usage["context"].get("used_percentage") is not None else []
    parts += [f"{label} {limits[key]['used_percentage']:.0f}%" for key, label in (("five_hour", "5h"), ("seven_day", "7d"))
              if (limits.get(key) or {}).get("used_percentage") is not None]
    return " · ".join(parts)


def cmd_statusline(a, base):
    """Claude Code status line: send context and limit use to the page, then print a
    status line (yours, with --then, or a short one). Never fails the status line."""
    raw = sys.stdin.read()
    try:
        usage = usage_of(json.loads(raw or "{}"))
    except ValueError:
        usage = None
    if usage:
        try:
            call("POST", "/api/usage", usage, timeout=1.5)
        except AwdError:
            pass  # the page is not running: the status line still shows
    if a.then:
        out = subprocess.run(a.then, shell=True, input=raw, capture_output=True, text=True).stdout
        print(out, end="")
    elif usage:
        print(short_status(usage))
    return 0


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
        print(f"{path}: {server_url()}{r['url']}")
    report(r)


def cmd_remove(a, base):
    report(call("DELETE", base))


STATUS_COMMANDS = [("start", "in_progress"), ("done", "done"), ("fail", "failed"),
                   ("skip", "skipped"), ("block", "blocked"), ("reset", "pending")]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="awd", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--agent", default=os.environ.get("AWD_AGENT"), help="agent name (default $AWD_AGENT)")
    p.add_argument("--sub", metavar="NAME", help="report as a subagent of --agent, inside its tab")
    p.add_argument("--url", help="server URL (default: the server this copy belongs to, $AWD_URL or http://127.0.0.1:8765)")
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

    s = sub.add_parser("answered", help="the person answered a page question in your chat: close it")
    s.add_argument("answer", help="their answer, as they gave it ('-' for stdin)")
    s.add_argument("--id", help="question id (default: the only open question)")
    s.set_defaults(func=cmd_answered)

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

    s = sub.add_parser("statusline", help="as Claude Code's status line: show context and 5h/7d limit use on the page")
    s.add_argument("--then", metavar="CMD", help="your own status line command: gets the same input, its output is shown")
    s.set_defaults(func=cmd_statusline, no_agent=True)

    sub.add_parser("show", help="print the agent's state as JSON").set_defaults(func=cmd_show)
    sub.add_parser("remove", help="remove the agent's tab").set_defaults(func=cmd_remove)
    return p


def main(argv=None) -> int:
    p = build_parser()
    a = p.parse_args(argv)
    if not a.agent and not getattr(a, "no_agent", False):
        p.error("set AWD_AGENT or pass --agent NAME")
    global SERVER, SESSION, PARENT
    SERVER, SESSION = a.url, a.session
    name = a.agent or ""
    if a.sub:
        PARENT, name = name, f"{name}:{a.sub}"
    base = "/api/agents/" + urllib.parse.quote(name, safe="")
    try:
        return a.func(a, base) or 0
    except AwdError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    sys.exit(main())
