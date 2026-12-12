# Agent Work Display

A local web page that shows, live, what coding agents plan and do. Agents report
tasks, subtasks, status and log lines over HTTP (`awd.py` or plain JSON). Browsers
get updates over a WebSocket, with one tab per agent. People message an agent from
the page, and the agent long-polls for the messages. It is one Python process
(aiohttp) plus one static HTML page, and runs on localhost with no authentication.

## Known stack — use what you already know

These are standard and used the standard way. There are no cards for them: read the code
and apply the usual idioms.

- **aiohttp server**: in `server.py`, with the checks that keep other websites out in `origin.py`. Routes are on one `web.RouteTableDef`. State is a single `Store` in `app["store"]`.
- **Plain JSON-over-HTTP API + one WebSocket** (`/ws`): the server pushes the full agent object on every change (`{"type":"agent"}`), not diffs. A snapshot is sent on connect.
- **Long-polling** for user feedback: `GET /api/agents/{name}/feedback?wait=N` waits on a per-agent `asyncio.Event`. `awd` reads with `peek=1` and confirms with `POST .../feedback/read` after printing, so a dying reader loses nothing; `watch=1` makes a newer `awd watch` replace the older one.
- **Agent state follows activity**: `wake()` in `server.py` moves idle/done/waiting to working on every agent call that does work (not while a question is open); change the state only through `set_state()`, which stamps `state_ts`.
- **Subagents** (`awd --sub NAME`) are agents of their own, named `main:NAME`, with `parent` set by `subagent_guard`. They can only report: `main_agent_only()` refuses messages and questions, so those stay with the main agent and its watch. The page shows them in a row inside the main agent's tab.
- **Usage meters** (`POST /api/usage`, from `awd.py statusline`) live in `Store.usage`, in memory only: never put them in `state.json`.
- **Persistence is one JSON file** (`data/state.json`, gitignored), rewritten atomically (tmp + `os.replace`) on every change. It has a top-level `version`. `migrate()` in `server.py` runs the ordered `MIGRATIONS` steps on load.
- **Frontend is vanilla HTML/CSS/JS** in `static/index.html`, with no build step and no framework. It re-renders the active agent from state with `innerHTML`, and always escapes through `esc()` (in `static/markdown.js`, with the markdown renderer) or `rich()`, which escapes and then adds code blocks and mermaid. Read aloud (`static/speak.js`) uses the Web Speech API with natural voices only, and keeps its settings in `localStorage`.
- **Images in messages**: `static/images.js` collects them, `static/annotate.js` draws on them (shapes in image pixels, on a canvas). They go by `POST .../feedback`, are stored like attachments, and `awd` saves them as files for the agent. The server accepts only the types in `IMAGE_TYPES`, told by their first bytes.
- **Mermaid** is `static/vendor/mermaid.min.js` (gitignored), downloaded by `make vendor` (part of `make setup`) with a pinned version and sha256 in the `Makefile`. The page loads it as a script (`MERMAID_URL`) only when a diagram is on screen. To upgrade, change `MERMAID_VERSION` and `MERMAID_SHA256` together. Rendered SVGs are cached by source, because the page rebuilds on every update.
- **Attachments** are files in `data/media/<id>` (random ids, never the agent's file name). `/media/{id}` serves them under `MEDIA_CSP` (sandboxed), so an SVG or HTML file cannot script this origin. Keep that header.
- **Ask Claude** (`ask.py`) runs the installed Claude Code (`claude -p`) and is on when `claude_path()` finds one; `make ask-setup` is the fallback that installs the Claude Agent SDK's copy. Keep each question isolated (the `ISOLATED` flags, a temp `cwd`); never read or store credentials. `AWD_CLAUDE` points tests at a stand-in.
- **`awd.py` is stdlib-only** (argparse + urllib). Keep it free of dependencies, because agents run it with any `python3`, outside the venv.

## Commands

```sh
make run                 # create .venv if needed, install requirements, serve http://127.0.0.1:8765/
make demo                # run a simulated agent against the server (server must run)
make check               # smoke test: a throwaway server driven through awd.py (CI runs it)
make run PORT=9009       # another port; HOST=0.0.0.0 to listen on all interfaces
.venv/bin/python server.py --port 8799 --state /tmp/s.json   # second instance for testing
AWD_AGENT=x python3 awd.py plan "A" "B"                      # report as agent "x"
gh release create vX.Y.Z --target main --notes "..."         # release.yml attaches the archive and SLSA provenance
```

## Change rules

- The agent protocol has four parts that must agree: `server.py` routes, `awd.py`,
  `AGENT_PROMPT.md` (what agents are told, served filled in at `/instructions`) and the API table in `README.md`. Change all of them together, and add a check to `tests/smoke.py`.
- The macOS app (`wrappers/macos`) bundles a copy of the server: `SERVER_FILES` and `static/`
  in its `Makefile`. A new file the server reads must be added there. After changing
  `requirements.txt`, run `make -C wrappers/macos lock`.
- When `state.json`'s shape changes, append a step to `MIGRATIONS` (`STATE_VERSION` follows). Never edit a shipped step.
- Workflows pin actions to commit SHAs and install from hash-locked `.github/requirements/*.txt`
  (OpenSSF Scorecard). After changing a `.in` file run `make ci-locks`. The SLSA generator in
  `release.yml` stays on its tag on purpose: its verification needs the tag.

## Code health

- aihealth is pinned to v0.8.1. Install it into the venv once per clone:
  `.venv/bin/pip install "git+https://github.com/epatel/ai-health@78f091bad7ab79df679a454915fec103564b2c57"  # v0.8.1`
- Before committing, run `.venv/bin/aihealth delta` and fix new or worsened smells it
  reports in code you touched (exit code 1 = health degraded).
- `.venv/bin/aihealth scan .` gives an overview of the codebase.

## Cards

@CARDS.md
