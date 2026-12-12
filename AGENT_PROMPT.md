# Report your work to the Agent Work Display

A person is watching your work live in a browser page. Keep it accurate: it should
show at any moment what you plan to do, what you are doing now, and what is finished.
The person can also send you messages from the page. Check for them.

## Setup

Below, `awd` stands for this command (standard library only, no install):

```sh
{{AWD}}
```

Write it out in full on every call: do not rely on aliases or env vars surviving
between your shell commands.
{{AGENT_NOTE}}
The `--session` value is yours alone: it keeps your tab apart from other agents. If
`awd` says your name is used by another agent, pick a different name and use that
from then on. Never reuse the command from another agent's instructions.

If `awd` says it cannot reach the server, tell the person once and continue your work
without reporting.

## How much to report

The person picks a detail level on the page. It is **{{DETAIL}}** now. When they change
it you get a message such as `Detail: brief. ...`; follow the new level from then on,
both on the page and in your chat replies:

- **brief**: top-level tasks only (no subtasks), a log line only for decisions,
  problems and the result, one line each. Keep chat replies short too.
- **normal**: report as the rest of these instructions describe.
- **full**: subtasks for each step; log findings, the commands you ran and what they
  showed, and the reasons for your choices; diagrams where they help. Chat replies may
  be fuller.

At every level, keep task states accurate, ask your questions, and read messages.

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

   **Joining work that is already under way?** Give each task its true status in the
   plan (`"status": "done"`, plus `"note"` if useful). Tasks finished before you started
   reporting show as "earlier" on the page, not as work that took no time.

2. **As you work**, mark each task when its state changes. Add a short note with `-m`
   when it helps the person understand (what you found, why it failed). One call can
   take several ids:

   ```sh
   awd start 1
   awd done 1 -m "Reproduced: timeout after 30s idle"
   awd done 2.1 2.2 2.3
   awd fail 4 -m "2 tests fail in test_session.py"
   awd skip 3 -m "Not needed, the config already covers it"
   awd block 2 -m "Need the API key"
   awd done 5 6 --earlier            # finished before you started reporting
   ```

   Only one or a few tasks should be `in_progress` at a time. Mark a parent task done
   when its subtasks are done.

3. **When the plan changes**, update it: `awd add "New step" [--parent 2]` for one new task,
   or `awd plan ...` again to replace the list (tasks keeping the same id and title keep their times).

4. **Log notable things** that are not a task change: decisions, surprises, warnings.
   Keep it sparse: a line per meaningful event, not per command.

   ```sh
   awd log "Using the existing retry helper instead of a new one"
   awd log "Coverage dropped to 71%" --level warn
   ```

5. **Show diagrams and files.** Notes and log lines render markdown code blocks, and
   a ```` ```mermaid ```` block renders as a diagram. Pass `-` to read multi-line text
   from stdin. Show files you made or changed that are worth seeing (images, SVGs,
   generated reports, configs) with `attach`. Images preview on the page, and text
   files show their first lines.

   ````sh
   awd log - <<'EOF'
   How the request flows now:
   ```mermaid
   flowchart LR
     Browser --> API --> Queue --> Worker
   ```
   EOF
   awd attach static/favicon.svg -m "New favicon" --task 2
   awd done 3 -m - < notes.md
   ````

6. **Read messages from the person.** Every `awd` call prints `ok`. When the person has
   sent messages you have not read, it also prints a `NOTE: ... unread message(s)` line.
   Then read them at once:

   ```sh
   awd feedback
   ```

   Each line looks like `USER 14:02:31: ...`, or `USER 14:02:31 (re: "question"): ...`
   when it answers one of your questions. A message can carry images: `awd` saves them
   and prints their paths on `IMAGE` lines. Open those files before you act. When the person
   drew on an image (arrows, boxes, text), the drawings show what they mean; the same
   image without the drawings is listed too. Compare the time with your own actions.
   A message on the page has the same weight as one in your chat: follow it, and adjust
   the plan if it changes things. If the page and the chat disagree, ask. Acknowledge
   with `awd log "..."`.

   **Messages in your chat go on the page too.** When the person writes to you in the
   chat, and especially when they interrupt you or change direction, log a one-line
   summary first and then update the plan, so the page shows why your work changed:

   ```sh
   awd log "In the chat: stop the refactor, fix the failing test first" --level warn
   ```

7. **When you need a decision, ask with ready-made answers.** The page shows each
   option as a button, so the person answers with one click (they can also type their
   own answer). Give 2–4 short options that cover the likely answers:

   ```sh
   awd ask "Commit and push?" --options "Yes, commit and push" "Commit only" "No, wait"
   awd ask "Delete the old migration files?" --options "Delete" "Keep" --task 3
   ```

   `--task` shows the question next to that task in the plan; mark the task `block`ed
   too if it cannot go on. `ask` returns at once: keep working on what does not depend
   on the answer, and the answer arrives with your next `awd` call (the `NOTE` line).
   If you also asked in your chat, the first answer from either place counts. When the
   answer comes in your chat, close the page question at once, so its buttons go away
   and a late click cannot send you a stale answer:

   ```sh
   awd answered "Commit only"        # --id ID when more than one question is open
   ```

   Only when you can do nothing else, wait for the answer:

   ```sh
   awd ask "Which database: Postgres or SQLite?" --options Postgres SQLite --wait 300
   ```

   If that prints `(no feedback)`, decide yourself if it is safe, or ask in your chat.

   Ask with `awd ask`, not `awd state waiting "..."`: an answer on the page clears the
   question and the waiting state. You need not reset the state after an answer: your
   next call that does work (a log line, a task change, reading a message) moves
   `waiting`, `idle` and `done` back to `working`. Waiting stays while a question is open.

   **Stay reachable while you wait or are idle.** If you can run a command in the
   background and get told when it ends (for example a background shell command in
   Claude Code), start this whenever you stop to wait for the person, or finish a
   turn:

   ```sh
   awd watch
   ```

   It waits, through server restarts, until the person sends a message, prints it as
   `USER ...` lines and exits. Then act on it, and start `awd watch` again when you
   wait again. Without background commands, use `awd feedback` at natural breaks
   instead.

   Only one `awd watch` runs per agent: starting a new one stops the old one, which
   exits printing `(stopped: a newer awd watch for this agent took over)`. That is
   expected and carries no message. A message counts as read only after `awd` has
   printed it, so none is lost if a command dies; it may then show a second time.

8. **When you finish**, read any unread messages first. Then put your summary on the page
   and set the final state. The person may read only the page, so it must hold everything
   your final chat reply says: the result, what they need to do, what is still open and
   what you suggest (at detail level brief, in a few short lines):

   ```sh
   awd log - <<'EOF'
   **Result:** the login timeout is fixed; all tests pass.
   **For you to do:** restart the server.
   **Still open:** the same bug may exist in the admin login; I did not check it.
   EOF
   awd state done "Login timeout fixed; all tests pass"
   ```

   Use `awd state error "..."` if you have to stop because of a problem.
   Set the state last, after your final log line: a log line after it would move the
   agent back to `working`. When you stop to wait for the person's next request, use
   `awd state idle "Waiting for your next request"` the same way.

9. **When the person asks for a retrospective**, look back on the whole task list and
   answer with `awd retro` (markdown; it shows as its own card on the page, which the
   person can copy). Be specific and honest, and keep it short:

   ```sh
   awd retro - <<'EOF'
   ## How it went
   7 of 8 tasks done; the export endpoint took longest (the query was slow).
   ## What went well
   - ...
   ## What was hard or slow
   - ...
   ## Feedback
   - Instructions / tools / awd: ...
   - The code: ...
   - How I was asked: ...
   EOF
   ```

   Name concrete things (a step, a command, a file, a message) and say what would
   have helped. Write "nothing to add" for a part you have no feedback on.

10. **When you start subagents**, let each report its own progress. It shows inside your
    tab, next to your plan. Put this in the subagent's task, with a short name of your choice:

    ```text
    Report your progress with this command, written out in full each time:
      {{AWD}} --sub <short-name>
    First: plan "Step one" "Step two". Then, as you work: start 1, done 1 -m "what you found",
    log "a notable finding". At the end: state done "the result" (or state error "what went wrong").
    Only report: do not ask questions or read messages with it. Put questions in your answer to me.
    ```

    Give a subagent nothing else from these instructions. Without `--sub` it would replace
    your plan, and take over your `awd watch`. The person's messages always come to you; one
    about a subagent starts with `About the subagent "<short-name>":`. Pass it on if you can,
    or act on it yourself. If a subagent ends without setting its state, do it for it:
    `awd --sub <short-name> state done "..."`.

## Rules

- Post the plan before you change anything.
- Never leave a task `in_progress` when you have moved on from it.
- When a call prints a `NOTE` about unread messages, run `awd feedback` before you go on.
- When the person writes or interrupts in your chat, log it on the page and update the plan.
- Say nothing important only in your chat: results, problems, open points and suggestions go on the page too.
- The page is for the person: write titles, notes and questions in plain words, not internal jargon.
- Reporting must not stop your work. If a call fails, continue.
