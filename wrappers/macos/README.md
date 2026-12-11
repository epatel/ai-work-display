# Agent Work Display for macOS

A small native app that shows the page in its own window instead of a browser tab.

```sh
cd wrappers/macos
make            # builds build/Agent Work Display.app (needs the Xcode command line tools)
make install    # copies it to ~/Applications
make open       # builds and launches it
```

## What it does

- On launch it checks for a server on `127.0.0.1:8765`. If one is running (for example from
  `make run`), the app uses it and leaves it running on quit. If not, it runs `make setup` in
  this repo and then starts `.venv/bin/python server.py`. On quit it stops the server it started.
- Server output goes to `~/Library/Logs/AgentWorkDisplay/server.log` (View → Show Server Log).
- Closing the window keeps the app and the server running, so agents can keep reporting.
  Click the Dock icon to bring the window back.
- When an agent needs attention (the page's title starts with `●`), the Dock icon shows a
  badge and bounces once if the app is in the background.
- Attachments and external links open in the default browser. View → Open in Browser
  (⇧⌘O) opens the page there too.

## Settings

The repo path is written into the app when it is built, so rebuild the app after moving the
repo. You can also change the path and the port without rebuilding:

```sh
defaults write local.agent-work-display repo /path/to/ai-work-display
defaults write local.agent-work-display port 9009
```

`AWD_REPO` and `AWD_PORT` in the environment work too (`open --env AWD_PORT=9009 …`).

The app is signed ad hoc for this machine only. It is not notarized, so build it on each Mac
where you use it.
