## 1. Summary

AquaSentinel now keeps the selected district, evidence and case controls together when browser requests finish out of order. An interrupted fallback update preserves the previous queue, and a ranking exception takes the service out of readiness. Repeated DMA evidence reads serve more requests per second at all three tested loads. The ranking model and policy were retained, and both revisions passed all five scenario checks and both holdout controls.

## 2. Change log

| Commit | Change and reason | Files touched | Judging criterion |
|---|---|---|---|
| d9846a8 | Freeze original submission for comparison | Original tree and .gitignore | Reproducibility |
| 107f9a6 | Rank ten candidates before implementation | handoff/PLAN.md | Documentation |
| e385590 | Detect a failed pipeline even when the database responds | app/main.py, tests/test_platform.py, docs/{RESILIENCE,JOURNAL}.md, both readiness.txt | Deployment, resilience |
| db30834 | Replace a complete fallback snapshot in one rename | app/pipeline.py, tests/test_platform.py, docs/{RESILIENCE,JOURNAL}.md, both snapshot.txt | Resilience |
| fb0aaf8 | Check the shipped model on fresh episodes, document calibration and hydraulic evaluation limits | handoff/tools/model_check.py, both model_check.json, tests/test_platform.py, docs/{VALIDATION,JOURNAL}.md | Intelligence |
| 2c65dae | Cache evidence per computed ranking to reduce repeat read cost | app/main.py, tests/test_platform.py, docs/{ARCHITECTURE,LOADTEST,JOURNAL}.md, both detail.txt | Operator app, load |
| 68f5a11 | Clear stale case controls and ignore superseded evidence responses | app/static/app.js, docs/{RESPONSIBLE_DESIGN,JOURNAL}.md, handoff/tools/selection_check.py, both selection.txt | Operator workflow, safe behavior |
| 0597783 | Check duplicate types, stable neighbors and linked audit closure on both revisions | tests/test_platform.py, docs/{VALIDATION,JOURNAL}.md, both scenario_contracts.txt | Scenarios and case workflow |
| 6d0acad | Archive the CLI, browser, deployment and load captures with rerun tools | handoff/evidence, handoff/tools/{capture.sh,verify.sh,ui_smoke.py}, loadtest/results, README.md, docs/LOADTEST.md | Deployment and documentation |
| aqua-audit-report | Publish this report and the independent repeat load captures. Resolve its own commit hash with `git rev-parse aqua-audit-report` | handoff/HANDOFF_REPORT.md, both verification-loadtest.txt | Documentation |

## 3. Before/after metrics table

Evidence filenames below are relative to both `handoff/evidence/before/` and `handoff/evidence/after/` unless specified. The load table uses the final run. The earlier post-cache run remains in after/loadtest-interim.txt.

| Metric | Before | After | Delta | Reproduction command | Evidence |
|---|---:|---:|---:|---|---|
| Tests passed / total | 14/14 | 20/20 | +6 | python3 -m pytest -q tests | tests.txt |
| Test pass rate | 100% | 100% | 0 pp | same | tests.txt |
| Training CV ROC-AUC / night-flow ROC-AUC | 0.9866 / 0.8792 | 0.9866 / 0.8792 | 0 / 0 | cat app/models/loss_model_meta.json | loss_model_meta.json |
| Training CV Brier | 0.0350 | 0.0350 | 0 | same | loss_model_meta.json |
| Fresh simulator ROC-AUC / night-flow ROC-AUC | 0.9958 / 0.9102 | 0.9958 / 0.9102 | 0 / 0 | PYTHONPATH=. python3 "$tools/model_check.py" | model_check.json |
| Fresh Brier / stale subset Brier | 0.0208 / 0.1087 | 0.0208 / 0.1087 | 0 / 0 | same | model_check.json |
| Holdout controls correct | 2/2 | 2/2 | 0 | python3 -m app.cli holdout on a clean baseline | holdout.txt |
| Readiness when ranking raises | 200 | 503 | Failure now visible | verify.sh readiness probe | readiness.txt |
| Snapshot regression checks passed | 0/2 | 2/2 | +2 | verify.sh snapshot probe | snapshot.txt |
| Correct DMA after late response / old case controls visible during switch | No / yes | Yes / no | Both corrected | selection_check.py against a running server | selection.txt |

For the queue table run `python3 -m app.cli bootstrap`, optionally `python3 -m app.cli replay X`, then `python3 -m app.cli queue`. IDs omit the common DMA prefix.

| State | Before, ranks 1 / 2 / 3 | After, ranks 1 / 2 / 3 | Delta | Evidence |
|---|---|---|---|---|
| Baseline | GUL-014 / MDP-007 / JTR-002 | GUL-014 / MDP-007 / JTR-002 | Same | queue.txt |
| A | GUL-014 / MDP-007 / DHN-003 | GUL-014 / MDP-007 / DHN-003 | Same | queue_A.txt |
| B | GUL-014 / MDP-007 / DHN-003 | GUL-014 / MDP-007 / DHN-003 | Same | queue_B.txt |
| C | GUL-014 / MDP-007 / JTR-002 | GUL-014 / MDP-007 / JTR-002 | Same | queue_C.txt |
| D | GUL-014 / MDP-007 / JTR-002 | GUL-014 / MDP-007 / JTR-002 | Same | queue_D.txt |
| E | MDP-007 / GUL-014 / JTR-002 | MDP-007 / GUL-014 / JTR-002 | Same | queue_E.txt |

Run `python3 loadtest/loadtest.py --base http://127.0.0.1:18000` against each revision. Each cell below gives before, after and signed change. Durations are milliseconds. The fresh queue p50 and p95 include recomputation, lock waits and the HTTP round trip.

| Path | Workers | Requests/s (before / after / change) | p50 (before / after / change) | p95 (before / after / change) | Errors (before / after / change) |
|---|---:|---:|---:|---:|---:|
| Queue | 10 | 1812.1 / 1830.0 / +17.9 | 3.0 / 3.1 / +0.1 | 14.8 / 13.3 / -1.5 | 0 / 0 / 0 |
| Queue | 25 | 1311.7 / 1181.8 / -129.9 | 12.8 / 13.6 / +0.8 | 55.1 / 63.2 / +8.1 | 0 / 0 / 0 |
| Queue | 50 | 1255.9 / 1090.7 / -165.2 | 28.8 / 32.7 / +3.9 | 110.3 / 128.6 / +18.3 | 0 / 0 / 0 |
| Fresh queue | 5 | 50.6 / 50.0 / -0.6 | 96.3 / 97.8 / +1.5 | 116.6 / 116.5 / -0.1 | 0 / 0 / 0 |
| Fresh queue | 10 | 50.9 / 50.5 / -0.4 | 192.7 / 195.1 / +2.4 | 219.0 / 214.6 / -4.4 | 0 / 0 / 0 |
| DMA evidence | 10 | 883.6 / 1615.3 / +731.7 | 11.3 / 3.4 / -7.9 | 15.8 / 16.5 / +0.7 | 0 / 0 / 0 |
| DMA evidence | 25 | 626.7 / 1194.9 / +568.2 | 29.4 / 13.7 / -15.7 | 115.9 / 61.3 / -54.6 | 0 / 0 / 0 |
| DMA evidence | 50 | 298.9 / 1211.8 / +912.9 | 109.7 / 29.9 / -79.8 | 475.5 / 115.3 / -360.2 | 0 / 0 / 0 |

Evidence for every load row is in both loadtest.txt files. Full latency distributions are summarized by p50, p95, p99, maximum and mean in loadtest/results/loadtest_20261204T051912Z.json and loadtest_20261204T052652Z.json. The intermediate run is loadtest_20261204T052325Z.json.

## 4. Scenario check

Each column comes from a fresh baseline. The API assertions cover the linked case, report annotations and dispatch decision. Read scenario_contracts.txt alongside scenario_A.txt through scenario_E.txt and their corresponding queues.

| Scenario | Requirement | Before | After |
|---|---|---|---|
| A | Treat the billing spike as an artifact, send it to desk review, exclude it from field proposals | Pass. JTR-002 billing_review, no crew type | Pass. Same decision |
| B | Collapse duplicate and echo reports, cap confidence, verify before dispatch | Pass. DHN-003 had 10 reports, 4 explicit copies, 2 echoes, 4 independent reports. Confidence 0.55 and field verification first | Pass. Same counts, cap and action |
| C | Freeze the stale and offline DMAs, lower confidence and preserve live neighbors | Pass. GUL-014 kept rank 1 and score 79.5, confidence 0.83 to 0.37. MDP-007 kept rank 2 and score 68.5, confidence 0.64 to 0.26. The other six kept rank, score, confidence and action | Pass. Same affected set and values |
| D | Explain the demand surge alongside evidence of physical loss | Pass. MDP-007 has both hypotheses and a multi-cause explanation | Pass. Same outcome |
| E | Close WO-8831 and its linked case, retain ownership and audit the closure, reduce priority | Pass. Work-order assignee crew_lead_night retained, resolution leak_repaired, case and work-order closure events present. GUL-014 fell from 79.5 to 29.1 | Pass. Same closure and score change |

Both versions returned HTTP 428 for assignment without required review and HTTP 409 for an illegal transition. Chrome rendered eight queued DMAs, the top DMA's evidence and five factor labels on both versions. The delayed-selection test then exposed the baseline panel mismatch.

## 5. Regressions and trade-offs

The queue served fewer requests per second at 25 and 50 readers. Its median and tail latencies rose at those levels. At 10 readers its median rose by 0.1 ms even as p95 fell. Both forced-compute levels lost some throughput and their medians rose. At five workers fresh p99 improved, while at ten it rose. Evidence p95 and p99 also rose at ten readers despite higher throughput. Its slowest request took 1,866.2 ms, up from 67.3 ms. Queue mean and maximum also rose at 25 and 50 readers. Fresh-compute mean rose at both levels and its maximum rose at ten workers. All eight rows and the raw JSON are retained. The fallback publication now creates and renames a temporary file per fresh computation. These laptop runs cannot isolate how much of a timing change comes from that work or from competing load. The evidence cache uses memory proportional to the requested DMAs and serializes cold fills within a worker. The case safety fix briefly clears controls during a district change.

The post-cache interim benchmark and final run show run-to-run variation. A separate end-to-end rerun also completed on both revisions. The two verification-loadtest.txt captures record that repeat. Queue outputs, scenario summaries, holdout results, fresh-model JSON and browser smoke results reproduced exactly. The model's high fresh-seed ROC-AUC comes from the same simulator family. The two FastAPI lifecycle deprecation warnings appeared in both suites.

## 6. Tried and reverted

No product change was reverted. An early browser test read a DevTools navigation event before the page had loaded. Its corrected version waits for navigation and matches the response ID. One CLI capture reached its machine-info step while the script was being edited and exited early. It was rerun from the start. The baseline's first local server bind and optional CPU-name probe hit sandbox restrictions. The completed native benchmarks used the same loopback port and settings. The two run-notes.txt files record these issues.

## 7. Leakage and honesty statement

The loss model, hydraulic coefficients, feature list, fusion weights and thresholds were retained. No new component was fitted. The existing model uses 4,000 simulated training episodes from seed 11. The fresh check uses 1,000 independent draws from the same generator at seed 7919, fixed before scoring. The evaluator passes only the model's feature matrix into prediction. Labels score the predictions, and condition names identify the stale subset after prediction. The pack's ground-truth tags are used for the offline holdout. Scenarios test explicit operating requirements. They were not used to tune the model or policy during this pass.

The historical hydraulic-only metric is in-sample. The stored loss-model CV AUC and Brier are out-of-fold. The audit copied the original model metadata to both columns and separately scored the shipped model. The fresh evaluation does not establish field calibration. The NLP implementation was untouched. There is no new annotated NLP precision or recall claim.

## 8. How to verify

Start in a clean clone or checkout containing the audit tag. Use Bash, Python with the project dependencies, Chrome, curl and Docker Compose. The recorded native environment is in machine.txt. The commands below use a disposable directory and isolated databases. Supply the Chrome executable for your OS. Port 18000 must be available for the native runs. The capture script logs six expected invalid starter rows.

```bash
git checkout d9846a8
audit_dir=$(mktemp -d)
git worktree add --detach "$audit_dir/before" d9846a8
git worktree add --detach "$audit_dir/after" aqua-audit-report
release="$audit_dir/after"
tools="$release/handoff/tools"
python3 -m venv "$audit_dir/venv"
source "$audit_dir/venv/bin/activate"
python3 -m pip install -r "$release/requirements-dev.txt" websockets==17.4
export CHROME='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
(cd "$audit_dir/before" && bash "$tools/verify.sh" "$release" "$audit_dir/results-before" before)
(cd "$release" && bash "$tools/verify.sh" "$release" "$audit_dir/results-after" after)
diff "$audit_dir/results-before/holdout.txt" "$audit_dir/results-after/holdout.txt"
diff "$audit_dir/results-before/model_check.json" "$audit_dir/results-after/model_check.json"
for state in '' _A _B _C _D _E; do
  diff "$audit_dir/results-before/queue$state.txt" "$audit_dir/results-after/queue$state.txt"
done
cat "$audit_dir"/results-{before,after}/loadtest.txt
git checkout -
```

The helper starts one uvicorn worker, runs the original load generator at its default levels and duration, and bootstraps before each replay. It runs each revision's own test suite, then executes the same release probes against both. Expected baseline regression failures are recorded in their own files. The release probes must pass. Performance depends on the host. Exact equality is expected for the queues, holdout and fresh-model JSON. Wall-clock timestamps and throughput vary.

From the original project directory at the release, run the deployment checks separately. This uses the project name and existing data volume associated with that directory. A pre-existing scenario can remain active.

```bash
docker compose up --build -d --wait
docker compose ps
curl -fsS http://localhost:8000/ready
curl -fsSG --data-urlencode 'query=up{job="aquasentinel"}' http://localhost:9090/api/v1/query
curl -fsS http://localhost:3000/api/dashboards/uid/aquasentinel |
  python3 -c 'import json,sys; d=json.load(sys.stdin)["dashboard"]; print(d["uid"], len(d["panels"]))'
```

The recorded rebuild reported the app healthy. All five readiness role checks returned ok. Prometheus returned 1 for app:8000. Grafana returned aquasentinel with 12 panels. The preserved volume still held scenario C. Its two degraded telemetry feeds remained visible. Raw responses are in after/compose.txt, ready.json, prometheus.json and grafana.json.

## 9. Open risks

- The stale subset's Brier loss was 0.1087 versus 0.0208 overall. Utility meter histories, confirmed repairs and adequately sized calibration groups are still needed before interpreting a score as a field probability.
- The throughput comparison exercised repeated reads of one DMA. Mixed ingest, simultaneous assignments, cache churn and SQLite writer contention remain unmeasured.
- Atomic rename protects concurrent readers and failed publication. Durability across power loss was not tested. A process killed before rename can leave a temporary file.
- The stale policy persists a score. The packaged C replay preserves its ordinal rank, but another DMA could overtake that score under a different overlay.
- The operator browser checks cover initial rendering and rapid selection. Role headers identify demo actors. Production authentication and broader accessibility testing remain open.
- The remaining PLAN.md candidates include weight sensitivity, independently annotated NLP evaluation, and overlapping B/C replay analysis.
