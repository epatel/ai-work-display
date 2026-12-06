# Agent Work Display

A live web page that shows what coding agents are doing: their plan (tasks and
subtasks), what is in progress, what finished, and an activity log. It has one tab
per agent. You can message an agent from the page, and the agent reads it.

![Two agents on the page: a plan with subtasks and times, a question with one-click answers, a mermaid diagram, a message marked as read, and an attached SVG with its preview](docs/screenshot.png)

Agents ask questions with ready-made answers (one click to reply), write markdown
(tables, lists, links, code) and mermaid diagrams in notes and messages, and attach files such as images, which preview on the page.
**ask for feedback** asks an agent to look back on its task list; its retrospective
shows as a card you can copy.

```mermaid
flowchart LR
  A[Agent] -- "awd.py / HTTP POST" --> S[Python server<br>aiohttp]
  S -- "WebSocket" --> B[Browser page<br>tabs per agent]
  B -- "feedback (WebSocket)" --> S
  A -- "awd.py feedback / long-poll GET" --> S
  S --> F[(data/state.json)]
```

## Run

```sh
make run            # creates .venv, installs aiohttp, serves http://127.0.0.1:8765/
make demo           # in another terminal: a fake agent works through a plan
make run PORT=9009  # another port (then: make demo PORT=9009, and AWD_URL=http://127.0.0.1:9009 for agents)
make tools          # ast status (agent tools); make tools_update runs ast update
```

Options: `.venv/bin/python server.py --host 0.0.0.0 --port 8765 --state data/state.json`.
The server listens on localhost only, unless you pass another `--host`. It has no authentication.

## Hook up an agent

Give the agent this line (`make run` prints it, and **connect agent** on the page
copies it):

> Run curl -s "http://127.0.0.1:8765/instructions" and follow those instructions while you work.

`GET /instructions` serves [`AGENT_PROMPT.md`](AGENT_PROMPT.md) filled in for this
server: the `awd.py` command with the server URL and a new **session token**. The
agent picks a short name for its tab. A name belongs to the session that uses it: the
server refuses it to another session (409) until the first one is done, stopped with
an error, or silent for 30 minutes. So every agent gets its own tab, even when you
give the same line to several agents. (`?agent=NAME` still works to set the name.)

`awd.py watch` blocks until you send a message and then exits, so an agent that can
run background commands (Claude Code can) stays reachable from the page while it is
idle. `awd.py` needs only the Python standard library, not the venv, and it runs on
the same machine as the server.

## Ask Claude about the progress (optional)

Above the message box, **Ask Claude about the progress** sends a question about the
open tab, such as "what is left?" or "which task took longest?", to Claude instead of
the agent. Claude answers from what the page knows (goal, tasks with times and notes,
questions, retrospectives, files and the last 300 activity lines), and the answer
shows as a card in the activity view. The agent is not interrupted.

It needs the [Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview),
an opt-in extra:

```sh
make ask-setup   # installs claude-agent-sdk (with a bundled Claude Code) into .venv
make run         # the server says whether asking is on
```

The SDK runs its bundled Claude Code, which uses the credentials already on your
machine: your Claude Code login, or `ANTHROPIC_API_KEY` if that is set. This project
never sees or stores them. `AWD_ASK_MODEL` picks the model (default: Claude Code's).
Each question runs isolated: no tools, no settings, hooks, CLAUDE.md or MCP servers,
and an empty working folder.

Anthropic's docs say: "Unless previously approved, Anthropic does not allow third
party developers to offer claude.ai login or rate limits for their products, including
agents built on the Claude Agent SDK." This project offers no login; each person runs
it on their own machine with their own credentials. Decide for your own use.

## HTTP API

All bodies are JSON. `{name}` is the agent (tab) name. An agent is created on first use.

| Method | Path | Body / query | Purpose |
|---|---|---|---|
| PUT | `/api/agents/{name}/plan` | `{goal?, tasks: [str \| {id?, title, status?, note?, subtasks?}]}` | Replace the task list |
| POST | `/api/agents/{name}/tasks` | `{title, parent?, id?, status?}` | Add a task |
| PATCH | `/api/agents/{name}/tasks/{id}` | `{status?, note?, title?, earlier?}` | Update a task (`earlier`: happened before reporting, no times) |
| DELETE | `/api/agents/{name}/tasks/{id}` | | Remove a task |
| POST | `/api/agents/{name}/attachments` | `{name, data: base64, caption?, task?}` | Attach a file (max 10 MB), shown with a preview |
| GET | `/media/{id}` | | An attached file (served sandboxed: no scripts) |
| POST | `/api/agents/{name}/retros` | `{text}` | A retrospective (markdown), shown as a card with copy |
| POST | `/api/agents/{name}/asks` | `{question}` | (Page) Ask Claude about this agent's work; the answer arrives over `/ws`. 501 without the SDK |
| POST | `/api/agents/{name}/questions` | `{text, options?: [str], task?}` | Ask the person; options become answer buttons |
| POST | `/api/agents/{name}/log` | `{message, level?: info\|success\|warn\|error\|question, task?}` | Activity line (`question` sets the state to waiting) |
| PATCH | `/api/agents/{name}` | `{state?: working\|idle\|waiting\|done\|error, message?, goal?}` | Agent state |
| GET | `/api/agents/{name}/feedback` | `?wait=SECONDS&peek=1` | Read user messages; long-polls up to `wait` |
| POST | `/api/agents/{name}/feedback` | `{text, reply_to?}` | Send a message to the agent (`reply_to`: question id) |
| GET | `/api/agents`, `/api/agents/{name}` | | Current state |
| DELETE | `/api/agents/{name}` | | Remove the tab |
| GET | `/instructions` | `?agent=NAME` (optional) | Agent instructions (markdown) with the awd command and a new session token |
| GET | `/ws` | | WebSocket: `snapshot`, `agent`, `removed` messages |

Task statuses: `pending`, `in_progress`, `done`, `failed`, `skipped`, `blocked`.

Agent calls may send `X-AWD-Session: TOKEN`; a call for a name that another live
session owns gets `409`. Agent calls answer `{"ok": true, "unread": N, ...}`, so `awd` can tell the agent about
unread messages on every call. Feedback messages come back as `{id, ts, text, re?}`,
where `re` is the question they answer. Notes, log lines and captions render ```` ``` ````
code blocks, `` `code` ``, `**bold**` and ```` ```mermaid ```` diagrams (`make setup`, which
`make run` runs, downloads a pinned mermaid into `static/vendor/` once and checks its
checksum; after that the page needs no internet). Attached files are
stored in `data/media/`. A free-text reply answers the only open question,
if exactly one is open.

## Files

- `server.py`: the HTTP and WebSocket server, which stores state in `data/state.json` (versioned for migrations)
- `static/index.html`: the page, with no build step
- `ask.py`: optional; answers questions about an agent's work with the Claude Agent SDK
- `awd.py`: the command-line client for agents
- `AGENT_PROMPT.md`: the template for agent instructions (`{{AWD}}`, `{{AGENT_NOTE}}`), served at `/instructions`
- `demo.sh`: a simulated agent
