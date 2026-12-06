#!/bin/sh
# Simulates an agent working, so you can watch the page. Server must be running.
set -e
cd "$(dirname "$0")"
export AWD_AGENT="${AWD_AGENT:-demo-agent}"
awd() { python3 awd.py "$@" | grep -v '^ok$' || true; }
awd plan --file - <<'JSON'
{"goal": "Add CSV export to the reports page",
 "tasks": [
   {"title": "Read the reports module", "status": "done", "note": "Done before reporting started"},
   {"title": "Backend", "subtasks": ["Add /export endpoint", "Write tests"]},
   {"title": "Frontend", "subtasks": ["Add export button", "Wire up download"]},
   "Update docs",
   "Commit"
 ]}
JSON
for id in 2.1 2.2; do awd start $id; sleep 2; done
awd done 2.1 2.2
awd done 2 -m "Endpoint streams rows, 6 tests pass"
awd log "The page already has a toolbar; putting the button there"
awd start 3.1; sleep 2; awd done 3.1
echo "demo: waiting up to 60s for an answer on the page..."
awd ask "Name the file reports.csv or reports-<date>.csv?" --options "reports.csv" "reports-<date>.csv" --wait 60
awd start 3.2; sleep 2; awd done 3.2 3
awd start 4; sleep 1; awd skip 4 -m "No user docs for this page yet"
awd block 5 -m "Waiting for your yes"
awd ask "Commit and push?" --options "Yes, commit and push" "Commit only" "No, wait" --task 5
echo "demo: answer the commit question on the page (polling 60s)..."
awd feedback --wait 60
awd done 5 -m "Committed"
awd state done "CSV export works end to end"
