[![CI](https://github.com/epatel/ai-work-display/actions/workflows/ci.yml/badge.svg)](https://github.com/epatel/ai-work-display/actions/workflows/ci.yml)
[![Audit](https://github.com/epatel/ai-work-display/actions/workflows/audit.yml/badge.svg)](https://github.com/epatel/ai-work-display/actions/workflows/audit.yml)
[![Release](https://img.shields.io/github/v/release/epatel/ai-work-display)](https://github.com/epatel/ai-work-display/releases/latest)
[![Code health](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/epatel/ai-work-display/badges/aihealth.json)](https://github.com/epatel/ai-work-display/actions/workflows/health.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/epatel/ai-work-display/badge)](https://scorecard.dev/viewer/?uri=github.com/epatel/ai-work-display)

<a href="https://claude.ai"><img src="made-with-claude.png" height="32" alt="Made with Claude"></a>

# Agent Work Display

Website: **https://epatel.github.io/ai-work-display/**

A live web page that shows what coding agents are doing: their plan (tasks and
subtasks), what is in progress, what finished, and an activity log. It has one tab
per agent. You can message an agent from the page, and the agent reads it.

![Two agents on the page, one with a row of subagents: a plan with times, a question with one-click answers, a mermaid diagram, and a message with a picture the person drew on](docs/screenshot.png)

Agents ask questions with ready-made answers (one click to reply), write markdown
(tables, lists, links, code) and mermaid diagrams in notes and messages, and attach files such as images, which preview on the page.
**+ image** adds images to your message (or paste or drop them). Click one to draw on it with
arrows, boxes, circles, a pen and text; **draw on it** does the same with an image an agent
attached. The agent gets the image with and without your drawings.
**Subagents** report too, when the agent that starts them passes on the command: they share
their main agent's tab, and a row below the tabs switches between them. They only report.
What you write there goes to the main agent.
**ask for feedback** asks an agent to look back on its task list; its retrospective
shows as a card you can copy.
**detail** (brief · normal · full, next to the agent's state) sets how much the agent
reports, on the page and in its chat; it gets a message when you change it.
**read aloud** speaks new activity (questions, task changes, log lines, warnings, agent
state; pick which, from all agents or the open tab) with a natural voice. It shows only in
browsers that have one, such as Edge (Andrew Multilingual is picked first); settings stay
in the browser.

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
make check          # smoke test: a throwaway server driven through awd.py (CI runs it)
make tools          # ast status (agent tools); make tools_update runs ast update
```

Options: `.venv/bin/python server.py --host 0.0.0.0 --port 8765 --state data/state.json`.
The server listens on localhost only, unless you pass another `--host`. It has no authentication.
It refuses requests from other websites, and host names it does not know (`403`). IP addresses,
`localhost`, the `--host` value and this machine's name work; add others with `--allow-host NAME`.
`--awd-copy PATH` copies `awd.py` to a fixed place at start and points agents there (the Mac app uses it).
That copy finds the server without `--url`, so agents keep working when the port changes.

On a Mac with Apple Silicon you can download the app from the
[latest release](https://github.com/epatel/ai-work-display/releases/latest), or build it:
`make -C wrappers/macos install` builds an app that shows the page in its own
window, with a Dock badge when an agent needs attention. It carries its own Python and
server, so `make notarize` there gives a copy for Macs without this repo. See
[wrappers/macos](wrappers/macos/README.md).

## Hook up an agent

Give the agent this line (`make run` prints it, and **connect agent** on the page
copies it):

> Run curl -s "http://127.0.0.1:8765/instructions" and follow those instructions while you work.

`GET /instructions` serves [`AGENT_PROMPT.md`](AGENT_PROMPT.md) filled in for this
server: the `awd.py` command (with the server URL, unless `--awd-copy` is used) and a new **session token**. The
agent picks a short name for its tab. A name belongs to the session that uses it: the
server refuses it to another session (409) until the first one is done, stopped with
an error, or silent for 30 minutes. So every agent gets its own tab, even when you
give the same line to several agents. (`?agent=NAME` still works to set the name.)

`awd.py watch` blocks until you send a message and then exits, so an agent that can
run background commands (Claude Code can) stays reachable from the page while it is
idle. `awd.py` needs only the Python standard library, not the venv, and it runs on
the same machine as the server.

## Limits at the top (optional)

The header can show how much of your 5-hour and weekly limits is used, and how full
the open tab's context window is. Claude Code hands these numbers to its status line
command after every reply; `awd.py statusline` passes them on to the page. Set it as
the status line in `~/.claude/settings.json` (use your port):

```json
{ "statusLine": { "type": "command",
    "command": "python3 /path/to/awd.py --url http://127.0.0.1:8765 statusline" } }
```

With the Mac app, leave out the port, because the app may pick another one:
`python3 \"$HOME/Library/Application Support/AgentWorkDisplay/awd.py\" statusline`

Already have a status line? Keep it with `--then`: it gets the same input, and its
output is what you see. `statusline --then "bash ~/.claude/statusline-command.sh"`

- The 5-hour and weekly numbers are your account's; Claude Code reports them for
  Pro, Max and Ultra plans.
- A tick on the 5h and 7d bars marks how much of the window has gone by, as the status
  line's pace marker does. Its color says where the current pace ends at the reset:
  green under 75%, amber under 100%, red under 120%, violet past that.
- The context percentage is the one Claude Code reports. With a compact limit it can be a
  share of that limit, not of the full window. Point at the meter to see the tokens and both.
- The context meter belongs to the tab whose `awd` calls come from the same Claude Code
  session (`awd` sends `CLAUDE_CODE_SESSION_ID` with each call). An agent that does not
  send one is matched by folder instead.
- Nothing is stored: the numbers live in the server's memory and are dimmed when they
  are over 15 minutes old. If the page is not running, the status line still works.

## Ask Claude about the progress (optional)

Above the message box, **Ask Claude about the progress** sends a question about the
open tab, such as "what is left?" or "which task took longest?", to Claude instead of
the agent. Claude answers from what the page knows (goal, tasks with times and notes,
questions, retrospectives, files and the last 300 activity lines), and the answer
shows as a card in the activity view. The agent is not interrupted.

It is on when the server finds [Claude Code](https://code.claude.com/docs/en/overview) on
your machine, also in the Mac app, and says so at start. It uses the credentials Claude Code
already has: your login, or `ANTHROPIC_API_KEY` if that is set. This project never sees or
stores them. Nothing is sent until you ask, and each question counts toward your Claude use.
`AWD_CLAUDE` picks another `claude` (empty: turn asking off), and `AWD_ASK_MODEL` the model.
Without Claude Code installed, `make ask-setup` installs the Claude Agent SDK (Python 3.10
or newer), which brings its own copy.

Each question runs isolated: no tools, no settings, hooks, CLAUDE.md or MCP servers,
an empty working folder, and no saved session.

Anthropic's docs say: "Unless previously approved, Anthropic does not allow third
party developers to offer claude.ai login or rate limits for their products, including
agents built on the Claude Agent SDK." This project offers no login; each person runs
it on their own machine with their own credentials. Decide for your own use.

## HTTP API

All bodies are JSON. `{name}` is the agent (tab) name. An agent is created on first use.

| Method | Path | Body / query | Purpose |
|---|---|---|---|
| PUT | `/api/agents/{name}/plan` | `{goal?, message?, tasks: [str \| {id?, title, status?, note?, subtasks?}]}` | Replace the task list |
| POST | `/api/agents/{name}/tasks` | `{title, parent?, id?, status?, note?, subtasks?}` | Add a task |
| PATCH | `/api/agents/{name}/tasks/{id}` | `{status?, note?, title?, earlier?}` | Update a task (`earlier`: happened before reporting, no times) |
| DELETE | `/api/agents/{name}/tasks/{id}` | | Remove a task |
| POST | `/api/agents/{name}/attachments` | `{name, data: base64, caption?, task?}` | Attach a file (max 10 MB), shown with a preview |
| GET | `/media/{id}` | | An attached file (served sandboxed: no scripts) |
| POST | `/api/agents/{name}/retros` | `{text}` | A retrospective (markdown), shown as a card with copy |
| POST | `/api/usage` | status line fields | Context and 5h/7d limit use from `awd.py statusline` (kept in memory) |
| POST | `/api/agents/{name}/detail` | `{detail: brief\|normal\|full}` | (Page) How much the agent reports; it gets a message when this changes |
| POST | `/api/agents/{name}/asks` | `{question}` | (Page) Ask Claude about this agent's work; the answer arrives over `/ws`. 501 without Claude Code |
| POST | `/api/agents/{name}/questions` | `{text, options?: [str], task?}` | Ask the person; options become answer buttons |
| POST | `/api/agents/{name}/questions/answered` | `{text, id?}` | The person answered in the agent's chat: close the question (default: the only open one), no message to deliver |
| POST | `/api/agents/{name}/log` | `{message, level?: info\|success\|warn\|error\|question, task?}` | Activity line (`question` sets the state to waiting) |
| PATCH | `/api/agents/{name}` | `{state?: working\|idle\|waiting\|done\|error, message?, goal?}` | Agent state (`state_ts` notes when it changed) |
| GET | `/api/agents/{name}/feedback` | `?wait=SECONDS&peek=1&watch=1` | Read user messages; long-polls up to `wait`. `peek`: leave them unread until confirmed. `watch`: the agent's watch; a newer one replaces it (`{"replaced": true}`) |
| POST | `/api/agents/{name}/feedback/read` | `{ids}` | Confirm messages the agent has shown; only then do they count as read |
| POST | `/api/agents/{name}/feedback` | `{text, reply_to?, images?: [{name, data: base64, marked?: base64, drawings?}]}` | Send a message to the agent (`reply_to`: question id, or `false` if it answers none). Up to 6 PNG, JPEG, GIF or WebP images, and then `text` may be empty; `marked` is the image with the person's drawings, `drawings` says what they are |
| GET | `/api/agents`, `/api/agents/{name}` | | Current state |
| DELETE | `/api/agents/{name}` | | Remove the tab |
| GET | `/instructions` | `?agent=NAME` (optional) | Agent instructions (markdown) with the awd command and a new session token |
| GET | `/ws` | | WebSocket: `snapshot`, `agent`, `removed`, `usage` and `error` messages; the page sends `feedback`, `detail` and `delete` |

Task statuses: `pending`, `in_progress`, `done`, `failed`, `skipped`, `blocked`.

The state follows the activity: an agent call that does work (plan, task add, change or
removal, log line, attachment, retrospective, reading messages) moves `idle`, `done` and
`waiting` to `working`, except `waiting` while a question is open. Set the state last.

A subagent (`awd --agent MAIN --sub NAME`) is the agent `MAIN:NAME`, and its calls send
`X-AWD-Parent: MAIN` (URL-quoted). `MAIN` must exist. Its `parent` is `MAIN`; reading messages,
asking questions and getting messages answer `400`. Removing `MAIN` removes its subagents.

Agent calls may send `X-AWD-Session: TOKEN`; a call for a name that another live
session owns gets `409`. Agent calls answer `{"ok": true, "unread": N, ...}`, so `awd` can tell the agent about
unread messages on every call. Feedback messages come back as `{id, ts, text, re?, images?}`,
where `re` is the question they answer and each image is `{url, file, drawings, marked}`
(`marked`: `{url, file}` of the version with drawings, or null). `awd` saves them in a temporary folder. Notes, log lines and captions render ```` ``` ````
code blocks, `` `code` ``, `**bold**` and ```` ```mermaid ```` diagrams (`make setup`, which
`make run` runs, downloads a pinned mermaid into `static/vendor/` once and checks its
checksum; after that the page needs no internet). Attached files are
stored in `data/media/`. A free-text reply answers the only open question,
if exactly one is open.

## Files

- `server.py`: the HTTP and WebSocket server, which stores state in `data/state.json` (versioned for migrations)
- `origin.py`: refuses other websites and unknown host names
- `static/index.html`: the page, with no build step
- `static/markdown.js`: `esc()` and the markdown renderer used by the page
- `static/images.js`, `static/annotate.js`: images in your messages, and drawing on them
- `static/speak.js`: read aloud (Web Speech API, natural voices only)
- `ask.py`: optional; answers questions about an agent's work with Claude Code
- `awd.py`: the command-line client for agents
- `AGENT_PROMPT.md`: the template for agent instructions (`{{AWD}}`, `{{AGENT_NOTE}}`), served at `/instructions`
- `demo.sh`: a simulated agent
- `tests/smoke.py`: the smoke test (`make check`)
- `.github/workflows/`: CI, CodeQL, dependency audit, code health badge, OpenSSF Scorecard, and release provenance (SLSA)
- `.github/requirements/`: the hash-locked tools the workflows install (`make ci-locks` regenerates them)
- `SECURITY.md`: how to report a vulnerability

## License

MIT, see [LICENSE](LICENSE).
