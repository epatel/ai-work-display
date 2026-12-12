# Agent Work Display for macOS

A native app that shows the page in its own window. It carries its own Python and a copy of
the server, so the Mac it runs on needs neither Python nor this repo.

```sh
cd wrappers/macos
make            # builds build/Agent Work Display.app (needs the Xcode command line tools)
make install    # copies it to ~/Applications
make open       # builds and launches it
make check      # builds it, runs the smoke test with its Python, then starts and quits it
```

## What is inside

Two processes: the Swift app, and the Python server it starts. The server listens on
`127.0.0.1` only.

```mermaid
flowchart TB
  subgraph swift["Process 1: the Swift app"]
    main["main.swift<br>window, Dock badge"]
    web["Web view<br>shows the page"]
    srv["Server.swift<br>picks port, starts server"]
    main --> web
    main --> srv
  end
  subgraph py["Process 2: the Python server, bundled"]
    server["server.py<br>127.0.0.1"]
    ask["ask.py"]
    server --> ask
  end
  srv == "starts and stops" ==> server
  web <-- "live page" --> server
  server --> state[("state.json<br>media, log")]
  server <-- "awd.py" --> agents["Your agents"]
  ask --> claude["Your Claude Code"]
```

- `Contents/Resources/python`: CPython from
  [python-build-standalone](https://github.com/astral-sh/python-build-standalone), pinned by
  release and sha256 in the `Makefile`, with Tk, IDLE, headers and pip removed. The
  packages in `requirements-app.txt` (aiohttp and its dependencies, hash-locked) are
  installed into it. After changing `../../requirements.txt`, run `make lock` (needs `uv`).
- `Contents/Resources/server`: `server.py`, `origin.py`, `ask.py`, `awd.py`,
  `AGENT_PROMPT.md` and `static/` (with mermaid), copied from the repo at build time. Rebuild the app to pick up
  server changes.

The app is built for the architecture of the Mac that builds it (arm64 or x86_64). It is
about 60 MB. Ask Claude works when Claude Code is installed on the Mac; it is not bundled.

## What it does

At start:

```mermaid
flowchart LR
  A[App opens] --> B{"A display server on<br>ports 8765 to 8774?"}
  B -- yes --> C[Use it, and leave it<br>running on quit]
  B -- no --> D[Start the bundled server<br>on the first free port]
  D --> E[Wait until it answers]
  C --> F[Show the page]
  E --> F
```

- On launch it checks for a server on `127.0.0.1:8765`. If one is running (for example from
  `make run` in the repo), the app uses it and leaves it running on quit. If not, it starts
  the bundled server and stops it on quit (also when the app gets SIGTERM). If another
  program holds the port, the app tries the next nine (8766–8774): it uses an Agent Work
  Display server it finds there, or starts its own on the first free one. `/instructions`
  gives agents the port in use.
- State and attachments are kept in `~/Library/Application Support/AgentWorkDisplay/`
  (`state.json` and `media/`), not in the repo's `data/`.
- Agents connect as usual. The app copies `awd.py` to its Application Support folder at each
  start and `/instructions` points there, so agents keep working when the app is moved.
  They need a `python3` of their own to run it.
- Server output goes to `~/Library/Logs/AgentWorkDisplay/server.log` (View → Show Server Log).
- Closing the window keeps the app and the server running, so agents can keep reporting.
  Click the Dock icon to bring the window back.
- When an agent needs attention (the page's title starts with `●`), the Dock icon shows a
  badge and bounces once if the app is in the background.
- Attachments and external links open in the default browser. View → Open in Browser
  (⇧⌘O) opens the page there too.

## Settings

```sh
defaults write local.agent-work-display port 9009
defaults write local.agent-work-display state ~/Development/ai-work-display/data/state.json
```

`state` makes the bundled server use another state file, such as the repo's, to see the
agents from `make run`. Only one server can use a file at a time: stop `make run` first, or
the app's server refuses to start (the server log says so). `AWD_PORT` in the environment also sets the port
(`open --env AWD_PORT=9009 …`).

## Version

The app's version is in `VERSION`, separate from the server's release tags.
The build number is the repo's commit count. Both go into `Info.plist` and the zip's name
(`AgentWorkDisplay_<version>+<build>-<arch>.zip`).

```sh
make bump               # 0.1.0 -> 0.1.1
make bump PART=minor    # 0.1.1 -> 0.2.0
make bump PART=major    # 0.2.0 -> 1.0.0
```

To release: bump `VERSION` and commit it, then run `make notarize` (after that commit, so the
build number matches). `make upload` attaches the zip to the latest GitHub release (or
`TAG=vX.Y.Z`). It refuses if the bundled server files differ from that release's tag, so the
app always carries the same server as the release it is attached to.

## Notarized copy for other Macs

`make` signs the app ad hoc, so that build runs only on the Mac that built it. To make a copy
that opens on any Mac, notarize it.

Put the signing and notary settings in `wrappers/macos/.env` (gitignored, `KEY=value` per
line, no quotes):

```sh
SIGNING_IDENTITY=Developer ID Application: <name> (<team id>)
APPLE_ID=<apple id>
TEAM_ID=<team id>
APP_PASSWORD=<app-specific password>
```

Then run `make notarize`. It writes `build/AgentWorkDisplay_<version>+<build>-<arch>.zip`.

`make notarize` signs every binary in the app (the Python executable, its libraries and
extension modules) and then the app, all with `SIGNING_IDENTITY`, the hardened runtime and a
timestamp (`sign.sh`). If that setting is missing, it uses the first "Developer ID
Application" identity in the keychain. It uploads the app to Apple and waits for the result,
then staples the ticket, checks the app with `spctl` and zips it. If Apple rejects the app,
the notary log is printed. Any setting can also be passed on the command line. Without
`APP_PASSWORD`, it uses notarytool credentials stored in the keychain under `NOTARY_PROFILE`
(default `awd-notary`, saved with `xcrun notarytool store-credentials`).
