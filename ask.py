"""Answer a person's question about one agent's work, with the Claude Agent SDK.

This is optional. The server turns it on only when `claude_agent_sdk` is installed
(`make ask-setup`). The SDK runs its bundled Claude Code, which uses the credentials
this machine already has: a Claude Code login or ANTHROPIC_API_KEY. This module
never sees or stores them.

Each question runs isolated, from the agent's data alone: no tools, no settings,
hooks, CLAUDE.md or MCP servers, and an empty working folder.
"""

import asyncio
import os
import tempfile
import time

try:
    from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKError, ResultMessage, query
    AVAILABLE = True
except ImportError:  # the SDK is an opt-in extra
    AVAILABLE = False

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


def options(cwd: str) -> "ClaudeAgentOptions":
    return ClaudeAgentOptions(system_prompt=SYSTEM, tools=[], setting_sources=[], strict_mcp_config=True,
                              max_turns=1, cwd=cwd, model=MODEL)


async def run(prompt: str) -> "ResultMessage | None":
    """One isolated Claude Code turn; its final ResultMessage."""
    result = None
    with tempfile.TemporaryDirectory(prefix="awd-ask-") as cwd:
        async with asyncio.timeout(TIMEOUT):
            async for message in query(prompt=prompt, options=options(cwd)):
                if isinstance(message, ResultMessage):
                    result = message
    return result


def text_of(result: "ResultMessage | None") -> str:
    if result is None:
        raise AskError("Claude Code ended without an answer")
    if result.is_error or not result.result:
        raise AskError(clip("; ".join(result.errors or []) or result.result or result.subtype, 300))
    return result.result


async def answer(question: str, agent: dict) -> str:
    """Claude's answer to `question`, from `agent`'s data. Raises AskError."""
    if not AVAILABLE:
        raise AskError("the Claude Agent SDK is not installed (make ask-setup)")
    try:
        result = await run(f"{context(agent)}\n\n## Question\n{question}")
    except TimeoutError:
        raise AskError(f"no answer within {TIMEOUT} s") from None
    except ClaudeSDKError as e:
        raise AskError(f"Claude Code failed: {clip(e, 300)}") from None
    return text_of(result)
