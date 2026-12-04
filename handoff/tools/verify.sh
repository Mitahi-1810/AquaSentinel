#!/usr/bin/env bash
# Run from either checkout. The first argument points to the release worktree.
set -eu
release=$(cd "$1" && pwd)
out=$2
revision=$3
mkdir -p "$out"
out=$(cd "$out" && pwd)
tools="$release/handoff/tools"
export VAR_DIR="$out/server-data"
export DB_PATH="$VAR_DIR/aquasentinel.db"
base=http://127.0.0.1:18000
if curl -fsS "$base/health" >/dev/null 2>&1; then
    echo "Port 18000 is already serving HTTP. Free it before starting the comparison." >&2
    exit 1
fi
python3 -m uvicorn app.main:app --host 127.0.0.1 --port 18000 --no-access-log > "$out/server.log" 2>&1 &
server=$!
trap 'kill "$server" 2>/dev/null || true; wait "$server" 2>/dev/null || true' EXIT
for ((attempt=0; attempt<90; attempt++)); do
    kill -0 "$server"
    if curl -fsS "$base/health" >/dev/null 2>&1; then break; fi
    sleep 1
done
curl -fsS "$base/health" >/dev/null
python3 loadtest/loadtest.py --base "$base" > "$out/loadtest.txt" &
benchmark=$!
bash "$tools/capture.sh" "$out" "$revision"
wait "$benchmark"
PYTHONPATH=. python3 "$tools/model_check.py" > "$out/model_check.json"
python3 "$tools/ui_smoke.py" "$base" --chrome "$CHROME" > "$out/browser.json"

# Run the release fault probes against the application in the current worktree.
cp "$release/tests/test_platform.py" "$out/test_probes.py"
PYTHONPATH=. python3 -m pytest -q "$out/test_probes.py" -k "scenario or workflow or holdout" > "$out/scenario_contracts.txt"
probe() {
    local name=$1 filter=$2 status=0
    PYTHONPATH=. python3 -m pytest -q "$out/test_probes.py" -k "$filter" > "$out/$name.txt" || status=$?
    if [[ "$revision" == before ]]; then test "$status" = 1; else test "$status" = 0; fi
}
probe readiness readiness_tracks
probe snapshot 'snapshot_reader or snapshot_publish'
probe detail 'dma_cache or parallel_dma'
status=0
python3 "$tools/selection_check.py" "$base" --chrome "$CHROME" > "$out/selection.txt" 2>&1 || status=$?
if [[ "$revision" == before ]]; then
    test "$status" = 1
    grep -q '"oldActionsVisible": true' "$out/selection.txt"
else
    test "$status" = 0
fi
