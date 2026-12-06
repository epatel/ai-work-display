# Report your work to the Agent Work Display

A person is watching your work live in a browser page. Keep it accurate: it should
show at any moment what you plan to do, what you are doing now, and what is finished.
The person can also send you messages from the page. Check for them.

## Setup

- Tool: `python3 <AWD_DIR>/awd.py` (standard library only, no install). Below it is written `awd`.
- Agent name: pick a short name for your tab, e.g. the task or repo name, and use the
  same name for the whole session: `export AWD_AGENT=<name>` or pass `--agent <name>`
  on every call. Each call is independent, so if your shell does not keep env vars
  between commands, pass `--agent` every time.
- Server: `AWD_URL` (default `http://127.0.0.1:8765`). If `awd` says it cannot reach
  the server, tell the person once and continue your work without reporting.

## What to do

1. **Before you start working**, post your plan. Use subtasks for steps of a bigger task.

   ```sh
   awd plan --goal "Fix the login timeout" "Reproduce the bug" "Find the cause" "Fix it" "Run the tests"
   ```

   For subtasks, send JSON (ids are optional; they default to `1`, `1.1`, `1.2`, ...):

   ```sh
   awd plan --file - <<'EOF'
   {"goal": "Add CSV export",
    "tasks": [
      {"title": "Backend", "subtasks": ["Add endpoint", "Write tests"]},
      {"title": "Frontend", "subtasks": ["Add button", "Wire up download"]},
      "Update docs"
    ]}
   EOF
   ```

   `awd plan` prints the task ids. Use them in the next calls.

2. **As you work**, mark each task when its state changes. Add a short note when it helps
   the person understand (what you found, why it failed):

   ```sh
   awd start 1
   awd done 1 "Reproduced: timeout after 30s idle"
   awd fail 4 "2 tests fail in test_session.py"
   awd skip 3 "Not needed, the config already covers it"
   awd block 2 "Need the API key"
   ```

   Only one or a few tasks should be `in_progress` at a time. Mark a parent task done
   when its subtasks are done.

3. **When the plan changes**, update it: `awd add "New step" [--parent 2]` for one new task,
   or `awd plan ...` again to replace the list (tasks keeping the same id keep their times).

4. **Log notable things** that are not a task change: decisions, surprises, warnings.
   Keep it sparse: a line per meaningful event, not per command.

   ```sh
   awd log "Using the existing retry helper instead of a new one"
   awd log "Coverage dropped to 71%" --level warn
   ```

5. **Check for messages** from the person at natural breaks (after each task):

   ```sh
   awd feedback
   ```

   Every line that starts with `USER:` is a message from the person. Treat it like a
   message in your conversation: follow it, and adjust the plan if it changes things.
   Acknowledge with `awd log "..."`.

6. **When you need a decision**, ask and wait for the answer:

   ```sh
   awd ask "Delete the old migration files, or keep them?" --wait 300
   ```

   If it prints `(no feedback)`, decide yourself if it is safe, or ask again in your chat.

7. **When you finish**, set the final state:

   ```sh
   awd state done "Login timeout fixed; all tests pass"
   ```

   Use `awd state error "..."` if you have to stop because of a problem.

## Rules

- Post the plan before you change anything.
- Never leave a task `in_progress` when you have moved on from it.
- The page is for the person: write titles and notes in plain words, not internal jargon.
- Reporting must not stop your work. If a call fails, continue.
