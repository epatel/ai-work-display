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

## Notarized copy for other Macs

`make` signs the app ad hoc, so that build runs only on the Mac that built it. To make a copy
that opens on any Mac, notarize it:

Put the signing and notary settings in `wrappers/macos/.env` (gitignored, `KEY=value` per
line, no quotes):

```sh
SIGNING_IDENTITY=Developer ID Application: <name> (<team id>)
APPLE_ID=<apple id>
TEAM_ID=<team id>
APP_PASSWORD=<app-specific password>
```

Then run `make notarize`. It writes `build/AgentWorkDisplay-<version>.zip`.

`make notarize` signs with `SIGNING_IDENTITY` and turns on the hardened runtime. If that
setting is missing, it uses the first "Developer ID Application" identity in the keychain.
It uploads the app to Apple and waits for the result, then staples the ticket, checks the app
with `spctl` and zips it. If Apple rejects the app, the notary log is printed. Any setting can
also be passed on the command line. Without `APP_PASSWORD`, it uses notarytool credentials
stored in the keychain under `NOTARY_PROFILE` (default `awd-notary`, saved with
`xcrun notarytool store-credentials`).

A notarized copy still needs a clone of this repo on the Mac where it runs: the app starts
that clone's `server.py`. If the path built into the app does not exist there, the app asks
for the folder on first launch and remembers it.
