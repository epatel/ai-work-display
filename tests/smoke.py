"""Smoke test: start a server on a free port with a throwaway state file and drive the
agent protocol through awd.py, the way an agent does. Standard library only.

    python tests/smoke.py            # uses the python running it for both server and awd
    make check
"""

import base64
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def get(url: str):
    with urllib.request.urlopen(url, timeout=5) as r:
        body = r.read().decode()
        return json.loads(body) if r.headers.get_content_type() == "application/json" else body


def post(url: str, data: dict, method: str = "POST"):
    req = urllib.request.Request(url, json.dumps(data).encode(), {"Content-Type": "application/json"}, method=method)
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def status(url: str, headers: dict, data: dict | None = None) -> int:
    """The HTTP status of a request with these headers, as a browser would send it."""
    address, _, path = url.removeprefix("http://").partition("/")
    conn = http.client.HTTPConnection(address, timeout=5)  # urllib cannot ask for a WebSocket
    try:
        conn.request("GET" if data is None else "POST", f"/{path}", data and json.dumps(data), headers)
        return conn.getresponse().status
    finally:
        conn.close()


def snapshot(base: str) -> dict:
    """The first WebSocket message, which the page gets when it connects."""
    conn = http.client.HTTPConnection(base.removeprefix("http://"), timeout=5)
    try:
        conn.request("GET", "/ws", headers={"Connection": "Upgrade", "Upgrade": "websocket",
                                            "Sec-WebSocket-Version": "13", "Sec-WebSocket-Key": "A" * 22 + "=="})
        stream = conn.getresponse().fp
        size = stream.read(2)[1]  # one unmasked text frame: 7-bit length, or 126/127 and a longer one
        if size >= 126:
            size = int.from_bytes(stream.read(2 if size == 126 else 8), "big")
        return json.loads(stream.read(size))
    finally:
        conn.close()


def wait_until_up(base: str, server: subprocess.Popen) -> None:
    for _ in range(100):
        if server.poll() is not None:
            sys.exit(f"server exited early with code {server.returncode}")
        try:
            get(base + "/api/agents")
            return
        except OSError:
            time.sleep(0.1)
    sys.exit("server did not start")


def check(cond: bool, what: str) -> None:
    if not cond:
        sys.exit(f"FAIL: {what}")
    print(f"ok  {what}")


def run(tmp: str) -> None:
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    server = subprocess.Popen([PY, str(ROOT / "server.py"), "--port", str(port), "--state", f"{tmp}/state.json",
                               "--awd-copy", f"{tmp}/a folder/awd.py"],
                              env={**os.environ, "AWD_CLAUDE": stand_in(tmp), "CLAUDECODE": "1"},
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_until_up(base, server)
        one_server_per_file(tmp)
        other_sites(base)
        awd_copy(base, Path(tmp) / "a folder" / "awd.py")
        earlier_plans(base)
        limits_are_kept(base)
        images(base)
        subagents(base)
        ask_claude(base)
        protocol(base, tmp)
    finally:
        server.terminate()
        server.wait(10)


def one_server_per_file(tmp: str) -> None:
    second = subprocess.run([PY, str(ROOT / "server.py"), "--port", str(free_port()), "--state", f"{tmp}/state.json"],
                            capture_output=True, text=True, timeout=30)
    check(second.returncode != 0 and "Another Agent Work Display server" in second.stderr,
          "a second server on the same state file refuses to start")


def other_sites(base: str) -> None:
    """No login, so other websites open in the same browser must be kept out."""
    evil = {"Origin": "https://evil.example", "Content-Type": "text/plain"}  # needs no CORS preflight
    feedback = base + "/api/agents/victim/feedback"
    check(status(feedback, evil, {"text": "hi"}) == 403, "another website cannot message an agent")
    check(status(feedback, {"Origin": "null"}, {"text": "hi"}) == 403, "a sandboxed page cannot message an agent")
    check("victim" not in get(base + "/api/agents"), "a refused message leaves no trace")
    upgrade = {"Connection": "Upgrade", "Upgrade": "websocket", "Sec-WebSocket-Version": "13",
               "Sec-WebSocket-Key": "AAAAAAAAAAAAAAAAAAAAAA=="}
    check(status(base + "/ws", {**upgrade, "Origin": "https://evil.example"}) == 403,
          "another website cannot open the WebSocket")
    check(status(base + "/ws", {**upgrade, "Origin": base}) == 101, "the page can open the WebSocket")
    check(status(base + "/api/agents", {"Host": "evil.example"}) == 403, "a foreign host name is refused (DNS rebinding)")
    check(status(base + "/api/agents", {"Host": base.replace("http://127.0.0.1", "localhost")}) == 200, "localhost works")
    image = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "image"}
    check(status(feedback, image) == 403, "an image tag on another website cannot read an agent's messages")
    link = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
    check(status(base + "/", link) == 200, "a link from another website opens the page")
    check(status(base + "/", {**link, "Sec-Fetch-Dest": "iframe"}) == 403, "another website cannot frame the page")


def awd_copy(base: str, copy: Path) -> None:
    check(copy.read_bytes() == (ROOT / "awd.py").read_bytes(), "--awd-copy places awd.py")
    check(f"python3 '{copy}' --session" in get(base + "/instructions"), "/instructions points at the copy, without a port")
    env = {**os.environ, "AWD_URL": "http://127.0.0.1:1"}  # meant for another server
    subprocess.run([PY, str(copy), "--agent", "no-url", "log", "hi"], env=env, check=True, capture_output=True, timeout=30)
    check("no-url" in get(base + "/api/agents"), "the copy finds the server without --url")


def earlier_plans(base: str) -> None:
    def awd(*args: str) -> None:
        subprocess.run([PY, str(ROOT / "awd.py"), "--url", base, "--agent", "plans", "--session", "p", *args],
                       check=True, capture_output=True, timeout=30)
    for work in ("First", "Second"):
        awd("plan", "--goal", work, f"{work} task")
        awd("start", "1")
        awd("log", f"{work} finding")
        awd("done", "1", "-m", f"{work} note")
        awd("log", f"{work} summary")
        post(base + "/api/agents/plans/feedback", {"text": f"after {work}"})
    awd("plan", "Third task")
    plans = get(base + "/api/agents/plans")["plans"]
    check([[e["message"] for e in p["log"]] for p in plans] == [
        ["First finding", "First summary"], ["after First", "Second finding", "Second summary"]],
        "an earlier plan keeps its messages and log; the next request belongs to the next plan")
    task = plans[0]["tasks"][0]
    check(task["note"] == "First note" and task["finished"] >= task["started"], "an earlier plan keeps notes and times")


def images(base: str) -> None:
    feedback = base + "/api/agents/images/feedback"
    plain, drawn = b"\x89PNG\r\n\x1a\nplain", b"\xff\xd8\xffdrawn"
    def b64(raw: bytes) -> str:
        return base64.b64encode(raw).decode()
    post(feedback, {"text": "Look", "images": [
        {"name": "a.png", "data": b64(plain), "marked": b64(drawn), "drawings": "1 arrow"},
        {"name": "b.png", "data": b64(plain)}]})
    post(feedback, {"text": "", "images": [{"name": "c.png", "data": b64(plain)}]})
    out = subprocess.run([PY, str(ROOT / "awd.py"), "--url", base, "--agent", "images", "feedback"],
                         check=True, capture_output=True, text=True, timeout=30).stdout
    paths = [Path(line.split(" (")[0].split()[-1]) for line in out.splitlines() if "IMAGE" in line]
    check([p.read_bytes() for p in paths] == [drawn, plain, plain, plain], "awd saves the images of a message as files")
    check([p.suffix for p in paths] == [".jpg", ".png", ".png", ".png"], "the files have the right image type")
    check("(the person drew on it: 1 arrow)" in out, "awd says what the person drew")
    check(": (image)" in out, "an image can be sent without text")
    for folder in {p.parent for p in paths}:
        shutil.rmtree(folder)
    bad = {"text": "x", "images": [{"name": "x.png", "data": b64(b"<svg onload=alert(1)>")}]}
    check(status(feedback, {"Content-Type": "application/json"}, bad) == 400, "a file that is not an image is refused")


def stand_in(tmp: str) -> str:
    """A claude that answers with how it was called, so the test needs no account."""
    path, script = Path(tmp) / "claude", Path(tmp) / "claude.py"
    path.write_text(f'#!/bin/sh\nexec "{PY}" "{script}" "$@"\n')  # a #! line cannot hold a path with spaces
    script.write_text("""\
import json, os, sys
asked = sys.stdin.read()
if "FAIL" in asked:
    sys.exit("broken on purpose")
print(json.dumps({"is_error": "LOGIN" in asked, "result": "Please log in" if "LOGIN" in asked else json.dumps(
    {"args": sys.argv[1:], "asked": asked, "files": os.listdir(), "nested": "CLAUDECODE" in os.environ})}))
""")
    path.chmod(0o755)
    return str(path)


def ask_claude(base: str) -> None:
    post(base + "/api/agents/asked/plan", {"tasks": ["Paint the fence"]}, "PUT")

    def ask(question: str) -> dict:
        post(base + "/api/agents/asked/asks", {"question": question})
        for _ in range(100):
            item = get(base + "/api/agents/asked")["asks"][-1]
            if item["status"] != "thinking":
                return item
            time.sleep(0.1)
        sys.exit("FAIL: no answer from the stand-in claude")

    check(snapshot(base)["features"]["ask"], "asking is on when Claude Code is found")
    call = json.loads(ask("What is left?")["answer"])
    check("Paint the fence" in call["asked"] and "What is left?" in call["asked"], "Claude gets the agent's data and the question")
    flags = " ".join(call["args"])
    check("--tools  --setting-sources  --strict-mcp-config --no-session-persistence" in flags and not call["files"]
          and not call["nested"], "a question runs isolated: no tools, settings, MCP servers or files")
    check(ask("LOGIN")["answer"] == "Please log in", "Claude Code's own error is shown")
    check("broken on purpose" in ask("FAIL")["answer"], "a crash of Claude Code is shown")


def subagents(base: str) -> None:
    def awd(*args: str, session: str = "m") -> subprocess.CompletedProcess:
        return subprocess.run([PY, str(ROOT / "awd.py"), "--url", base, "--agent", "lead", "--session", session, *args],
                              capture_output=True, text=True, timeout=30)
    check("must report before" in awd("--sub", "tests", "log", "hi").stderr, "a subagent needs a main agent")
    awd("plan", "Main work")
    for args in (("plan", "Sub work"), ("start", "1"), ("log", "found it"), ("done", "1"), ("state", "done")):
        check(awd("--sub", "tests", *args).returncode == 0, f"a subagent can report: {args[0]}")
    agents = get(base + "/api/agents")
    sub = agents["lead:tests"]
    check(sub["parent"] == "lead" and sub["tasks"][0]["status"] == "done", "a subagent has its own plan, tied to the main agent")
    check([t["title"] for t in agents["lead"]["tasks"]] == ["Main work"], "the main agent's plan is untouched")
    post(base + "/api/agents/lead/feedback", {"text": "for the main agent"})
    for args in (("feedback",), ("watch",), ("ask", "Which?"), ("log", "Which?", "--level", "question")):
        check("a subagent cannot" in awd("--sub", "tests", *args).stderr, f"a subagent cannot use {args[0]}")
    check("for the main agent" in awd("feedback").stdout, "the main agent still gets the message")
    check(awd("--sub", "tests", "log", "x", session="other").returncode != 0, "another session cannot report as a subagent")
    awd("ask", "Go on?", "--options", "Yes")
    post(base + "/api/agents/lead/feedback", {"text": "About tests", "reply_to": False})
    check(get(base + "/api/agents/lead")["questions"][0]["answer"] is None, "a message can leave the open question open")
    awd("remove")
    check("lead:tests" not in get(base + "/api/agents"), "removing the main agent removes its subagents")


def protocol(base: str, tmp: str) -> None:
    def awd(*args: str, session: str = "s1") -> str:
        r = subprocess.run([PY, str(ROOT / "awd.py"), "--url", base, "--agent", "smoke", "--session", session, *args],
                           capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            sys.exit(f"FAIL: awd {' '.join(args)} exited {r.returncode}: {r.stderr.strip()}")
        return r.stdout

    instructions = get(base + "/instructions")
    check("awd.py" in instructions and "--session" in instructions, "/instructions has the awd command and a session")
    check(get(base + "/").lstrip().lower().startswith("<!doctype html"), "the page is served")

    awd("plan", "--goal", "Smoke", "Read", "Write", "Test")
    awd("start", "1")
    awd("done", "1", "-m", "read it")
    awd("log", "a **markdown** line")
    agent = get(base + "/api/agents/smoke")
    tasks = agent["tasks"]
    check([t["status"] for t in tasks] == ["done", "pending", "pending"], "plan, start and done set task statuses")
    check(tasks[0].get("note") == "read it", "done -m keeps the note")
    check(any(e.get("message") == "a **markdown** line" for e in agent["events"]), "log reaches the activity")

    other = subprocess.run([PY, str(ROOT / "awd.py"), "--url", base, "--agent", "smoke", "--session", "s2", "log", "x"],
                           capture_output=True, text=True, timeout=30)
    check(other.returncode != 0, "another session cannot take a live agent's name (409)")

    post(base + "/api/agents/smoke/feedback", {"text": "hello from the page"})
    check("hello from the page" in awd("feedback"), "awd feedback prints a page message")
    check("hello from the page" not in awd("feedback"), "a printed message counts as read")

    Path(tmp, "note.txt").write_text("attached text")
    awd("attach", str(Path(tmp, "note.txt")), "-m", "a file")
    media = get(base + "/api/agents/smoke")["attachments"][0]
    check(get(f"{base}/media/{media['id']}") == "attached text", "attach stores a file served at /media/ID")

    state_follows_activity(base, awd)
    poll_keeps_no_name(base)
    context_by_session(base)
    detail_level(base, awd)

    awd("state", "done", "finished")
    check(get(base + "/api/agents/smoke")["state"] == "done", "state sets the agent state")


def detail_level(base: str, awd) -> None:
    check(get(base + "/api/agents/smoke").get("detail") == "normal", "a new agent's detail level is normal")
    awd("ask", "Merge?", "--options", "Yes", "No")
    post(base + "/api/agents/smoke/detail", {"detail": "brief"})
    a = get(base + "/api/agents/smoke")
    check(a["detail"] == "brief", "the page sets the detail level")
    check(not a["questions"][-1]["answered"], "a detail change does not answer an open question")
    check("Detail: brief." in awd("feedback"), "the agent gets a message about the new level")
    check("It is **brief** now" in get(base + "/instructions?agent=smoke"), "/instructions states the current level")
    post(base + "/api/agents/smoke/detail", {"detail": "brief"})
    check("(no feedback)" in awd("feedback"), "picking the same level again sends nothing")
    awd("answered", "No")
    post(base + "/api/agents/smoke/detail", {"detail": "normal"})
    awd("feedback")


def poll_keeps_no_name(base: str) -> None:
    """A long-poll that started before another session took the name over does not take it
    back when it ends (an old `awd watch` stopped after a new session started)."""
    def awd_as(session: str, *args: str) -> int:
        return subprocess.run([PY, str(ROOT / "awd.py"), "--url", base, "--agent", "poller", "--session", session,
                               *args], capture_output=True, text=True, timeout=30).returncode

    awd_as("old", "log", "hi")
    awd_as("old", "state", "done", "finished")

    def poll():
        req = urllib.request.Request(base + "/api/agents/poller/feedback?wait=2&peek=1",
                                     headers={"X-AWD-Session": "old"})
        urllib.request.urlopen(req, timeout=10).read()
    poller = threading.Thread(target=poll)
    poller.start()
    time.sleep(0.5)
    check(awd_as("new", "log", "taking over") == 0, "a new session takes over a done agent's name")
    poller.join()
    check(awd_as("new", "log", "still mine") == 0, "a poll that started before the takeover does not take the name back")
    check(awd_as("old", "log", "x") != 0, "the old session is refused after the takeover (409)")


def limits_are_kept(base: str) -> None:
    def send(**limits):
        post(base + "/api/usage", {"rate_limits": limits})
        return snapshot(base)["usage"]["limits"]
    first = send(five_hour={"used_percentage": 30}, seven_day={"used_percentage": 50})
    then = send(five_hour=None, seven_day={"used_percentage": 51})
    check(then["five_hour"] == first["five_hour"] and then["seven_day"]["used_percentage"] == 51,
          "a status line with only the weekly limit keeps the 5-hour one")
    check(then["seven_day"]["ts"] > then["five_hour"]["ts"], "each limit has its own update time")


def context_by_session(base: str) -> None:
    """Two Claude Code sessions in one folder: each context goes to its own agent."""
    def awd_as(agent, claude_session):
        env = {**os.environ, "CLAUDE_CODE_SESSION_ID": claude_session}
        subprocess.run([PY, str(ROOT / "awd.py"), "--url", base, "--agent", agent, "--session", agent, "log", "hi"],
                       env=env, check=True, capture_output=True, timeout=30)

    awd_as("ctx-a", "claude-a")
    awd_as("ctx-b", "claude-b")  # same folder, more recent
    for sid, pct in (("claude-a", 91), ("claude-b", 24)):
        r = post(base + "/api/usage", {"session_id": sid, "cwd": os.getcwd(), "context": {"used_percentage": pct}})
        check(r["agent"] == {"claude-a": "ctx-a", "claude-b": "ctx-b"}[sid],
              f"a status line from session {sid} goes to its own agent, not the last one in the folder")
    for name in ("ctx-a", "ctx-b"):
        urllib.request.urlopen(urllib.request.Request(f"{base}/api/agents/{name}", method="DELETE"), timeout=5)


def state_follows_activity(base: str, awd) -> None:
    def state():
        a = get(base + "/api/agents/smoke")
        return a["state"], a["message"], a.get("state_ts")

    awd("state", "waiting", "Commit?")
    _, _, since = state()
    check(state()[0] == "waiting" and since, "a state change notes its time (state_ts)")
    awd("log", "answered in the chat; committing")
    check(state()[:2] == ("working", ""), "a log line moves a hand-set waiting to working")

    awd("ask", "Push?", "--options", "Yes", "No")
    awd("log", "doing other work meanwhile")
    check(state()[0] == "waiting", "waiting stays while a question is open")
    qid = get(base + "/api/agents/smoke")["questions"][-1]["id"]
    post(base + "/api/agents/smoke/feedback", {"text": "Yes", "reply_to": qid})
    check(state()[0] == "working", "answering the question clears waiting")
    awd("feedback")

    out = awd("ask", "Rebase?", "--options", "Yes", "No")
    check("question id:" in out, "ask prints the question id")
    awd("answered", "Yes")
    a = get(base + "/api/agents/smoke")
    q = a["questions"][-1]
    check(q["answered"] and q["answer"] == "Yes" and q.get("via") == "chat", "answered closes a question answered in the chat")
    check(a["state"] == "working" and not any(not f["delivered"] for f in a["feedback"]),
          "a chat answer clears waiting and leaves no message to deliver")

    awd("state", "idle", "Waiting for your next request")
    awd("start", "2")
    check(state()[0] == "working", "starting a task wakes an idle agent")
    awd("done", "2")
    awd("state", "done", "all done")
    post(base + "/api/agents/smoke/feedback", {"text": "one more thing"})
    check(state()[0] == "done", "a message from the page alone does not change the state")
    awd("feedback")
    check(state()[0] == "working", "reading a message wakes a done agent")
    awd("log", "final summary")
    awd("state", "idle", "Waiting for your next request")
    check(state()[0] == "idle", "the state set after the last log line stays")


def main() -> None:
    os.chdir(ROOT)
    with tempfile.TemporaryDirectory(prefix="awd-smoke-") as tmp:
        run(tmp)
    print("smoke test passed")


if __name__ == "__main__":
    main()
