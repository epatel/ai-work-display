#!/bin/sh
# Simulates an agent working, so you can watch the page. Server must be running.
set -e
cd "$(dirname "$0")"
export AWD_AGENT="${AWD_AGENT:-demo-agent}"
awd() { python3 awd.py "$@"; }
awd plan --file - <<'JSON'
{"goal": "Add CSV export to the reports page",
 "tasks": [
   "Read the reports module",
   {"title": "Backend", "subtasks": ["Add /export endpoint", "Write tests"]},
   {"title": "Frontend", "subtasks": ["Add export button", "Wire up download"]},
   "Update docs"
 ]}
JSON
for id in 1 2.1 2.2; do awd start $id; sleep 2; awd done $id; done
awd done 2 "Endpoint streams rows, 6 tests pass"
awd log "The page already has a toolbar; putting the button there"
awd start 3.1; sleep 2; awd done 3.1
awd ask "Name the file reports.csv or reports-<date>.csv?" --wait 30
awd start 3.2; sleep 2; awd done 3.2; awd done 3
awd start 4; sleep 2; awd skip 4 "No user docs for this page yet"
awd state done "CSV export works end to end"
