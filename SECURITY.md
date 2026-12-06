# Security policy

## Supported versions

Only the latest release and `main` get fixes.

## What this project is

Agent Work Display is a local tool: one server on `127.0.0.1` with no authentication,
meant for one person on their own machine. Running it on another interface (`--host`)
exposes it to anyone who can reach that address; that is documented, not a vulnerability.

Things that are in scope, for example:

- a page, note, message or attachment that runs script in the page's origin
  (attachments are served under a sandboxing CSP for this reason)
- a way for another website to read from or write to a running server
- path traversal, or files written outside `data/`
- `awd.py`, the server or `ask.py` leaking credentials, or the Ask Claude feature
  reaching tools, files or settings it is meant to be isolated from

## Reporting a vulnerability

Report it privately via **Security → Report a vulnerability** on the
[repository page](https://github.com/epatel/ai-work-display/security/advisories/new).
Please do not open a public issue for it.

Include what you found, how to reproduce it and the version or commit. You can expect a
first answer within a week. Fixes are released as soon as they are ready, with credit
in the advisory unless you prefer otherwise.
