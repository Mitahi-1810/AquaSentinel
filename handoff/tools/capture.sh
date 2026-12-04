#!/usr/bin/env bash
set -eu
out=$1
export VAR_DIR="$PWD/var/audit-$2"
export DB_PATH="$VAR_DIR/aquasentinel.db"
mkdir -p "$out"
python3 -m app.cli bootstrap > "$out/bootstrap.txt"
python3 -m app.cli queue > "$out/queue.txt"
for scenario in A B C D E; do
 python3 -m app.cli bootstrap >/dev/null
 python3 -m app.cli replay "$scenario" > "$out/scenario_$scenario.txt"
 python3 -m app.cli queue > "$out/queue_$scenario.txt"
done
python3 -m app.cli bootstrap >/dev/null
python3 -m app.cli holdout > "$out/holdout.txt"
python3 -m pytest -q tests > "$out/tests.txt"
cp app/models/loss_model_meta.json "$out/"
(uname -sm; if command -v sw_vers >/dev/null; then sw_vers; fi; uptime; python3 -V) > "$out/machine.txt"
