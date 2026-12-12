#!/bin/sh
# Check a built app: its signature, the smoke test with its own Python, and that the app
# starts its server and stops it on quit. Uses a throwaway state file and port.
#   check.sh <app>
set -eu
app=$1
repo=$(cd "$(dirname "$0")/../.." && pwd)
port=8899
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

codesign --verify --strict --deep "$app"
PYTHONDONTWRITEBYTECODE=1 "$app/Contents/Resources/python/bin/python3" "$repo/tests/smoke.py"

# Run the binary directly: "open" would hide its process id and exit status.
"$app/Contents/MacOS/AgentWorkDisplay" -port $port -state "$tmp/state.json" &
pid=$!
tries=0
until [ -f "$tmp/awd-url" ] && curl -sf -m 2 "$(cat "$tmp/awd-url")/api/agents" >/dev/null; do
    tries=$((tries + 1))
    if [ $tries -gt 60 ]; then
        echo "FAIL: the app did not start its server"
        tail -20 "$HOME/Library/Logs/AgentWorkDisplay/server.log" || true
        kill $pid
        exit 1
    fi
    sleep 0.5
done
url=$(cat "$tmp/awd-url")
echo "ok  the app starts its server"
kill $pid
wait $pid || true
if curl -sf -m 2 "$url/api/agents" >/dev/null; then
    echo "FAIL: the server still runs after the app quit"
    exit 1
fi
echo "ok  the server stops when the app quits"
