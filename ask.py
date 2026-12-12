"""Answer a person's question about one agent's work, with Claude Code.

This is optional: it is on when Claude Code is found on this machine (see claude_path).
Claude Code uses the credentials the machine already has: its own login or
ANTHROPIC_API_KEY. This module never sees or stores them.

Each question runs isolated, from the agent's data alone: no tools, no settings,
hooks, CLAUDE.md or MCP servers, an empty working folder, and no saved session.
"""

import asyncio
import importlib.util
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

# Where Claude Code's installers put it. A Mac app does not get the shell's PATH.
PLACES = ["~/.local/bin/claude", "~/.claude/local/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude"]
ISOLATED = ["--tools", "", "--setting-sources", "", "--strict-mcp-config", "--no-session-persistence"]
# Set when this server was itself started from a Claude Code session: not for ours.
PARENT_SESSION = {"CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID"}
MODEL = os.environ.get("AWD_ASK_MODEL") or None  # None: Claude Code's default model
TIMEOUT = 180          # seconds for one answer
RECENT_EVENTS = 300    # how much of the activity log goes into the context
CLIP = 600             # characters kept from one note, event or message

SYSTEM = """\
You answer questions from a person who watches a coding agent's work on a live page.
Below the question's context is everything the page knows about that agent: its goal,
its state, the task list with statuses, times and notes, open questions, retrospectives,
files and its recent activity log, including the person's own messages to it.

Answer from that data only. If the data does not show something, say so plainly
instead of guessing. Times are local, and "Now" gives the current time.
Be brief and direct: a few sentences or a short list. Refer to tasks by number and
title. The page renders markdown (tables, lists, code) and ```mermaid diagrams.
You cannot reach the agent or change anything; the person can message the agent
from the page if something needs doing."""


class AskError(Exception):
    """Why a question got no answer, in words for the page."""


def clip(text, limit: int = CLIP) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def clock(ts) -> str:
    return time.strftime("%H:%M:%S", time.localtime(ts)) if ts else "?"


def duration(seconds: float) -> str:
    minutes, secs = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h{minutes:02d}m" if hours else f"{minutes}m{secs:02d}s"


def task_line(task: dict, depth: int) -> str:
    started, finished = task.get("started"), task.get("finished")
    when = ""
    if started and finished:
        when = f", {clock(started)}–{clock(finished)} ({duration(finished - started)})"
    elif started:
        when = f", since {clock(started)} ({duration(time.time() - started)} so far)"
    elif finished:
        when = ", done before reporting started"
    note = f" — {clip(task['note'])}" if task.get("note") else ""
    return f"{'  ' * depth}- #{task.get('id')} {task.get('title', '')} [{task.get('status')}{when}]{note}"


def task_lines(tasks: list, depth: int = 0) -> list[str]:
    lines = []
    for task in tasks:
        lines.append(task_line(task, depth))
        lines += task_lines(task.get("subtasks") or [], depth + 1)
    return lines


def event_line(ev: dict) -> str:
    parts = [clock(ev.get("ts")), ev.get("kind", "")]
    for key, fmt in (("task", "#{}"), ("title", "{}"), ("status", "→ {}"),
                     ("level", "[{}]"), ("state", "state={}")):
        if ev.get(key):
            parts.append(fmt.format(ev[key]))
    text = " ".join(str(p) for p in parts)
    return f"{text}: {clip(ev['message'])}" if ev.get("message") else text


def section(title: str, lines: list[str]) -> str:
    return f"## {title}\n" + ("\n".join(lines) if lines else "(none)")


def question_line(q: dict) -> str:
    status = f"answered: {clip(q.get('answer'))}" if q.get("answered") else "OPEN"
    return f"- {status} — {clip(q.get('text'))}"


def header(agent: dict) -> list[str]:
    state = f"State: {agent.get('state')}"
    if agent.get("message"):
        state += f" — {clip(agent.get('message'))}"
    return [f"Agent: {agent.get('name')}", f"Now: {clock(time.time())}",
            f"Goal: {agent.get('goal') or '(none)'}", state,
            f"Tab created {clock(agent.get('created'))}, last update {clock(agent.get('updated'))}"]


def earlier_answers(agent: dict) -> list[str]:
    done = [a for a in agent.get("asks", [])[-6:] if a.get("status") == "done"]
    return [f"- Q: {clip(a['question'])}\n  A: {clip(a['answer'], 1200)}" for a in done]


def earlier_plans(agent: dict) -> list[str]:
    lines = []
    for plan in agent.get("plans", []):
        lines.append(f"### {plan.get('goal') or '(no goal)'} — ended {clock(plan.get('ended'))}")
        lines += task_lines(plan.get("tasks", []))
    return lines


def context(agent: dict) -> str:
    """Everything the page knows about one agent, as compact text."""
    events = agent.get("events", [])
    files = [f"- {f.get('name')} ({f.get('mime')}, task {f.get('task') or '-'})" for f in agent.get("attachments", [])]
    return "\n\n".join([
        "\n".join(header(agent)),
        section("Tasks", task_lines(agent.get("tasks", []))),
        section("Earlier plans (finished, oldest first)", earlier_plans(agent)),
        section("Questions the agent asked", [question_line(q) for q in agent.get("questions", [])]),
        section("Retrospectives", [clip(r.get("text"), 2000) for r in agent.get("retros", [])]),
        section("Files", files),
        section(f"Activity (last {min(len(events), RECENT_EVENTS)} of {len(events)})",
                [event_line(e) for e in events[-RECENT_EVENTS:]]),
        section("Earlier questions you answered", earlier_answers(agent)),
    ])


def claude_path() -> str | None:
    """$AWD_CLAUDE, else the installed Claude Code, else the one in the Claude Agent SDK
    (make ask-setup). Looked up on every use: it may be installed while we run."""
    chosen = os.environ.get("AWD_CLAUDE")
    if chosen is not None:
        return shutil.which(chosen)
    sdk = importlib.util.find_spec("claude_agent_sdk")
    bundled = [str(Path(sdk.origin).parent / "_bundled" / "claude")] if sdk and sdk.origin else []
    candidates = ["claude", *map(os.path.expanduser, PLACES), *bundled]
    return next(filter(None, map(shutil.which, candidates)), None)


async def run(claude: str, prompt: str) -> tuple[bytes, bytes]:
    """One isolated Claude Code turn; its output and errors."""
    command = [claude, "-p", "--output-format", "json", *ISOLATED, "--system-prompt", SYSTEM]
    if MODEL:
        command += ["--model", MODEL]
    env = {key: value for key, value in os.environ.items() if key not in PARENT_SESSION}
    pipe = asyncio.subprocess.PIPE
    with tempfile.TemporaryDirectory(prefix="awd-ask-") as cwd:
        process = await asyncio.create_subprocess_exec(*command, cwd=cwd, env=env, stdin=pipe, stdout=pipe, stderr=pipe)
        try:
            return await asyncio.wait_for(process.communicate(prompt.encode()), TIMEOUT)
        finally:
            if process.returncode is None:  # timed out, or the server stops
                process.kill()
                await process.wait()


def text_of(out: bytes, err: bytes) -> str:
    """The answer in Claude Code's JSON result, or an AskError with its reason."""
    try:
        result = json.loads(out)
    except ValueError:
        raise AskError(f"Claude Code failed: {clip(err.decode(errors='replace') or 'no answer', 300)}") from None
    text = result.get("result")
    if result.get("is_error") or not text:
        raise AskError(clip(text or result.get("subtype"), 300))
    return text


async def answer(question: str, agent: dict) -> str:
    """Claude's answer to `question`, from `agent`'s data. Raises AskError."""
    claude = claude_path()
    if claude is None:
        raise AskError("Claude Code was not found on this machine")
    try:
        return text_of(*await run(claude, f"{context(agent)}\n\n## Question\n{question}"))
    except asyncio.TimeoutError:
        raise AskError(f"no answer within {TIMEOUT} s") from None
    except OSError as e:
        raise AskError(f"Claude Code did not start: {e.strerror}") from None
