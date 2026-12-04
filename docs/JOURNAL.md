# NeuraHack 2026 Final: Build Journal ("AquaSentinel")
Running log of every step, decision, result and dead end. This is the source material for the deck and script.
Format: `[HH:MM local] STEP | what | why | result/evidence`

## 0. Context
- Problem: **Water Loss & Leak Prioritization Command Platform** for a city water utility (WASA-like). Deliverable is a running platform, not a model score. There is no leaderboard; judges score against a 100-pt rubric:
  Intelligence & fusion 25 · Operator app & case workflow 20 · Ingest & scenarios 15 · Resilience & safe behaviour 15 · Deploy/observability/load test 15 · Docs & problem understanding 10.
- Live demo: the judge picks scenario **B (report flood)** or **C (stale pressure)** to replay, so both must be rehearsed.
- Machine: Apple M4, 10 cores, 16 GB, CPU-only by design. Docker was **not** installed at the start (asked the user to install it), so we also kept a no-Docker one-command launcher as a fallback.

## 1. Reading the data (10:00–10:10)
Key observations that shaped the design:
1. **Tiny history**: 4 days for GUL-014 / DHN-003 / MDP-007, 1 day for the other 5 DMAs. The brief requires extending the history, so we built a seeded, labelled generator (`source=generated`).
2. **Three loss "signatures" are hidden in the data**:
   - Physical leak: night flow AND apparent loss (inflow minus metered) both rise (GUL-014 +18% night flow, MDP-007 +52%).
   - Billing artifact: metered consumption jumps, inflow flat, so apparent loss goes **negative** (DHN-003 on 11-30, JTR-002 in scenario A).
   - Heat demand surge: consumption and inflow rise together, night flow flat, loss steady (MDP-007 on 11-29).
   We concluded a single anomaly score cannot tell these apart, so the temporal role does **pattern attribution**, not just detection.
3. **Citizen reports are messy**: Bangla, English and Banglish mixed, mislabelled language ("Mirpur 10 e shower e pani kom" tagged `en`), duplicates only partly marked (`duplicate_of`), missing DMA hints and lat/lon, and ambiguous landmarks ("Mirpur" alone). Scenario B has 10 reports that are really 1–2 independent signals.
4. **Crew constraint is real**: on 2025-12-01 evening only CREW-N1 (acoustic, 2 jobs) is free. The ranking has to turn into a feasible dispatch plan.
5. **Data quirks to handle in ingest**: `null` string for assignee_role, flag-only overlays (scenario C), pipe-separated flags vs array schema, and 6 invalid rows (negative value, bad timestamp, unknown DMA, unknown flag, non-numeric, missing id).

## 2. Architecture decision (10:10)
- **Backend**: Python FastAPI + SQLite. One deployable unit, zero external dependencies, CPU-only, reproducible.
- **Intelligence roles** (each a separate module under `app/roles/` with its own health status, so it can fail independently):
  1. Temporal / NRW anomaly: robust 28-day baseline (median/MAD), CUSUM on night flow, apparent-loss balance, Isolation Forest, plus pattern attribution (leak vs billing artifact vs demand surge).
  2. Hydraulic stress: pressure events, feed freshness, work-order age and SLA.
  3. Citizen reports NLP: script-based language re-detection, BN/EN/Banglish symptom lexicon, TF-IDF char n-gram dedup + time-window clustering, gazetteer landmark-to-DMA with ambiguity flagging, channel credibility, "effective independent reports".
  4. Impact ranker: LightGBM trained on generated labelled episodes, plus NRW kL/day band, critical sites within 400 m, population and SLA.
- **Fusion policy layer**: explicit, versioned rules on top of role outputs. Handles conflict (reports up but SCADA flat leads to verification-first), staleness (rank frozen, confidence capped), role-down (fuse the rest, surface the gap) and emits `confidence` + `review_required`.
- **Crew optimizer**: assigns ranked items to available crews by type/capacity. It is only ever a *recommendation*; a human approves (no auto-dispatch).
- **Frontend**: dependency-free HTML/JS served by the API (no CDN, so it works offline at the venue). Queue, evidence drawer, SVG map, cases, audit, system health, scenario controls, Bangla alert.
- **Ops**: /health, /metrics (Prometheus), JSON logs with PII redaction, docker-compose (app + Prometheus + Grafana), load test script plus report.

## Timeline
- [10:12] **Data layer**: schema-driven ingest (jsonschema with the Data_Pack schemas, plus strict UTC timestamps and a DMA foreign-key check). Handled the quirks: literal `null`, pipe flags converted to arrays, extra columns, and flag-only overlays.
  Result: **all 6 rows in invalid_ingest.csv rejected with a precise reason** (negative value, bad timestamp, unknown DMA DMA-XXX-999, unknown flag, non-numeric "abc", missing dma_id). Rejections are stored in `ingest_rejects` and logged as JSON.
- [10:14] **History extension**: seeded generator, 35 days per DMA anchored on each DMA's first starter row (weekday factor, AR(1) night-flow noise, ~4% `estimated` days, plus 2 labelled historical billing artifacts so the baselines must be robust). 280 rows, `source=generated`, exported to `var/generated/dma_metrics_generated.csv`. Starter rows untouched.
- [10:16] **First model training: a red flag caught.** The LightGBM loss model hit AUC ≈ 1.000 with `data_stale` among its top features. Cause: in the simulator every stale episode was a leak, so the model learned "stale means leak", the exact overconfidence the brief warns about.
  Fixes: (1) added stale-but-normal episodes; (2) **removed data-quality flags from the model entirely**, because staleness belongs to the fusion policy (confidence caps), not to the likelihood; (3) heavier-tailed noise (Student-t), per-DMA noise levels, smaller leaks (4–12%).
  Result after the fix: **CV AUC 0.987, PR-AUC 0.984, Brier 0.035** vs **0.879 for a single night-flow z-score**, which quantifies the brief's statement that a single global anomaly score is not sufficient. Stale + leak now gets p≈0.65, which is honest uncertainty. Report flood with no leak: p=0.04, so the model is not fooled by viral posts.
  Story beat: *"Our first model was perfect, and that is how we knew it was wrong."*
- [10:18] **Hydraulic weights learned** by logistic regression on the same episodes. Interesting finding: work-order *age* got ~0 weight, while work-order *type* (suspected_leak) and pressure-not-explained-by-demand carry the signal.
- [10:22] **Baseline ranking reproduces the brief's illustrative case** without hand-tuning: DMA-GUL-014 #1, night flow **+17%** vs 28d baseline (brief example +18%), WO-8831 open **13 d**, clinic **163 m**, NRW band **36–52 kL/d** (example 42–55), action "Acoustic crew: verify before excavation", and an auto-generated Bangla alert in the same structure as the brief's sample.
- [10:23] **Scenario dry-run A–E, first pass**: A, C and E behaved as expected; B and D exposed gaps:
  - B: the report flood ranked *below* an idle DMA, because the citizen signal only had a 15% weight. Fix: report-driven items get a *bounded, unverified* suspicion (≤0.45 × citizen signal), so they surface for verification without claiming certainty.
  - B: dedup only found explicit duplicates (10 → 6). Added **cross-lingual social-echo detection** (same DMA + same supply symptom + social + ≤30 min). Now **10 reports → 4 independent signals** (4 explicit duplicates, 2 cross-language echoes such as "WASA line dry Dhanmondi 27" vs "ধানমন্ডি ২৭-এ পানি নেই").
  - D: the explanation lacked the multi-cause story. Added a narrative line plus a Bangla sentence: "demand explains billed consumption, but 157 kL/d unbilled + night flow +65% are NOT explained by demand".
  - E: after WO-8831 closed as leak_repaired, GUL-014 stayed at score 48 because of the *pre-repair* pressure event and reports. Fix: **signals that predate a confirmed repair are retired**. GUL-014 falls from 80 to 29 ("monitor"), and the case auto-closes with the full transition chain in the audit.
  - D also surfaced a nice honesty behaviour: when as_of moves to 12-03, DMAs whose newest metrics are 48 h old automatically drop to low confidence ("newest metric row is 48 h old").
- [10:25] **Holdout self-test** (holdout_injection.csv completed with documented assumptions): BRD-005 leak (+65% night flow) detected with p=0.999; UTT-011 negative control p=0.009. **2/2 correct.**
- [10:25] **NLP language re-detection** caught 3 wrong labels in the starter data: RPT-1010 "Mirpur 10 e shower e pani kom" (en → Banglish), RPT-1020 "Dhanmondi road e matro trickle" (en → Banglish), RPT-1003 (mixed → bn).
- [10:27] **API** (FastAPI): queue, DMA detail, map, reports, dispatch plan, cases + transitions + audit + CSV export, ingest (CSV upload, raw CSV, JSON), scenario replay, reset, holdout, fault injection, /health, /ready, /metrics. Middleware records per-route latency/status in Prometheus, and every response carries an `X-Policy-Version` header.
  Resilience verified by curl: **DB down → /api/queue still 200 from the cached snapshot (`X-Degraded: cached-snapshot`), writes → 503 + Retry-After**; model down + reports role down → fallback ranker, gap surfaced, review forced.
  Gotcha: FastAPI needed `python-multipart` for uploads (startup crash, fixed and added to requirements).
- [10:30] **Operator UI** (vanilla JS, no CDN, so it works offline at the venue): ranked queue cards with factor bars and chips (review required / rank frozen / feed stale / case owner), decision brief in the brief's own format, copyable Bangla alert, weighted factor bars, alternatives considered, 4 role tiles, conflicts and resolutions, "what humans still decide", night-flow and apparent-loss sparklines (hollow points = generated history), case box with role-aware transitions, SVG ward map, crew-constrained dispatch proposal.
  Design choice: the **actor selector** (coordinator / crew lead / NRW analyst) stamps every audit entry, which covers the brief's three user roles.
- [10:33] **Deployment artifacts**: pinned `requirements.txt`, Dockerfile (python 3.12-slim, non-root user, healthcheck, trains the model at build time if missing), `docker-compose.yml` (app + Prometheus + Grafana with a provisioned 12-panel dashboard), k8s manifests + kustomization (readiness `/ready`, liveness `/health`, Prometheus annotations), a no-Docker `./run.sh`, and a Makefile. No hard-coded secrets: `ADMIN_TOKEN` and the Grafana admin password come from env.
- [10:35] **Automated tests: 14/14 pass** (`tests/test_platform.py`): invalid ingest, history labelled, baseline evidence, scenarios A–E, the review gate (HTTP 428 if a review_required case is assigned without explicit human confirmation), illegal transitions (409), model-down fallback, role-down gap, DB-down cached snapshot, holdout, language re-detection and ambiguity, health/metrics.
  **The tests caught a real demo-breaking bug**: `POST /api/ingest/invalid-test` was swallowed by the `/api/ingest/{entity}` route (422). The UI button would have failed live. Renamed to `/api/selftest/invalid-ingest`.
- [10:37] **Load test v1**: 0 errors, but throughput *fell* as concurrency rose (967 → 379 rps on /api/queue) and a full recompute took ~1 s (8 Isolation Forest fits).
- [10:40] **Load test v2** after (1) a serialized response cache keyed on data_version + fault state and (2) an Isolation Forest cache per baseline window: **/api/queue 1,938 rps p95 3.8 ms at c=10; 1,010 rps at c=50; full recompute 978 → 88 ms (11×). 0 errors in ~92k requests.** Full write-up in docs/LOADTEST.md.
- [10:44] Found a latent **stale-cache-after-reset** bug while reviewing: a reset re-initialises the DB, so `data_version` restarts and could collide with a cached response key, showing a pre-reset queue mid-demo. Fix: seed `data_version` from the epoch-ms clock at bootstrap (monotonic across resets).
- [10:46] **Docs written**: README (3 deploy paths, Data_Pack loading table, health checks), ARCHITECTURE (diagram, roles table, fusion weights, conflict-rule table, thresholds, limitations), DATA_NOTE, RESPONSIBLE_DESIGN, VALIDATION, RESILIENCE, DEMO_SCRIPT, LOADTEST.
- [10:48] User installed Docker. **`docker compose up --build` on a clean build: green first try** (6 min build, mostly pip wheels). App healthy, `/ready` passes all roles, queue identical to native, scenario C correct in the container, Prometheus target `up=1`, Grafana dashboard auto-provisioned.
- [10:52] **Containerised load test**: 0 errors; /api/queue 1,325 rps p95 27 ms at c=10; full recompute p50 106 ms. Grafana screenshot captured as observability evidence (`docs/figures/grafana_dashboard.png`).
- [10:53] Verified every claim in VALIDATION.md against live output. Bonus finding: **GUL-014 is flagged physical_loss 0.62 on 11-30, one day before the dataset's tagged onset (12-01)**, because CUSUM and night-flow drift catch the slow-onset leak early. MDP-007 11-29 is classified demand_surge 0.64 vs physical 0.23, matching its heat tag.

## Deck finished

All 16 slides are published to the deck artifact (https://claude.ai/artifact/SpSkq1DeGdtoJhs5bv7qCE). The speaker notes on each slide are the talk script. The last four slides cover operations and the load test, the A to E scenario table, known limits with next steps, and the close: "It doesn't send the crew. It tells a person where to look, why, and how sure it is." The close ends by offering to replay scenario B or C live.

## Improvement pass, 2026-12-04 (Dhaka)

- [11:18] Fixed readiness after a ranking exception. The same injected failure returned HTTP 200 at the baseline. A role-level fallback can still serve operators.
- [11:19] Changed fallback publication to preserve a complete previous ranking for readers during replacement. Tested a reader held across scenario C and a failed rename.
- [11:20] Evaluated the shipped model on a predeclared fresh simulator seed. The stale subset has higher Brier loss. Recorded reliability-bin counts and corrected the interpretation of the historical hydraulic-only score.
- [11:21] Cached encoded DMA detail within a ranking generation. Checked case updates, faults, forced recomputation, concurrent reads and unknown DMA handling.
- [11:23] Reproduced a case-panel race in Chrome. A late Mirpur response appeared under a Dhanmondi selection. Changed the panel to discard superseded responses and clear previous case controls during a selection change.
- [11:26] Tightened the scenario checks to count explicit copies and echoes separately, compare each unaffected DMA under C, and require a case closure audit entry as well as the work-order closure. Ran the same assertions on the baseline.

## Product push, 2026-12-04 (Dhaka)

Goal from the team after the judges' visit: intelligence and problem understanding carry the rank, so treat this as a product WASA could run tomorrow and prove it beats what exists.

- [11:47] Checked what the data pack supports. Pipe length, population and pressure in kPa are enough for the IWA water balance and the UARL formula. Noticed the night flow runs at about 60% of average hourly flow, which matches Dhaka's overnight tank refilling. Decided not to use absolute minimum-night-flow (BABE) leakage for that reason, and to say so in the product.
- [11:50] Looked up figures to cite: Dhaka WASA production cost Tk 25 per kL and residential tariff Tk 15.18 per kL (press reports), the BattLeDIM 2020 scoring idea, and a field study showing the UARL formula overstates performance at low pressure.
- [11:52] Built `app/economics.py`: water balance, indicative ILI with a validity flag, cost of waiting, people-equivalent, water lost so far. It does not touch the ranking, so scenario outcomes cannot move. Mohammadpur Beribadh comes out at Tk 3,700 a day, 987 people's water, ILI 8.2, band C.
- [11:54] Built `app/benchmark.py`. First run: our single-day model found 99.2% of leaks but raised 12.3% false alarms against 7.3% for the threshold rule. Added the two-night confirmation rule a control room would use: 96.8% found, 3.3% false alarms. Swept the threshold rule from 10% to 30% so we compare against its best setting, and reran on four more seeds. AquaSentinel won on both measures every time.
- [11:56] Redesigned the operator console in a light style: a stakes strip (taka, kilolitres, people), decision-first detail, an economics strip per district, and an Evidence tab with the benchmark.
- [11:58] Added a phone-first, Bangla-first field view for crew leads, an IWA water balance report with CSV export, and a field outcome log that reads resolutions back as a hit rate.
- [12:00] Tested scenarios B and C replayed together in both orders, since the brief says tied teams may be asked to. Both behaviours hold. 27 tests pass. Rebuilt the Docker stack and confirmed the container serves the new build.
- [12:05] Deck updated to 19 slides: new screenshots, plus slides on water economics, the benchmark and the field loop. Limits slide now points at the field outcome log as the path off simulated training data.
- [12:07] Rebuilt Docker with the final UI. Short load test against the container: /api/queue 1,309 rps at c=10 (p95 27.6 ms), full recompute p50 106.5 ms, 0 errors in about 34,000 requests. Same as before the economics layer, so it costs nothing measurable.
- [13:05] Judges repeated "build a system around your prediction", so added model operations: a prediction log with the inputs the model saw, an out-of-range check on every input, challenger training on field outcomes, a four-rule promotion gate, and audited promote and rollback. The first challenger failed the gate: same recall, false alarms up from 2.3% to 4.3%. Kept the gate strict.
- [13:15] Second UI pass for the live demo, which is website-only (no slides). A headline sentence built from live data, an Explain switch that tags each part of the screen with the brief requirement it answers, a Model tab, and an "unfamiliar input" chip on the queue. Bundled Inter fonts so it works offline. 29 tests pass. Rebuilt Docker; training a challenger inside the container takes about 8 seconds.
- [14:45] The team asked for a dashboard that moves while you watch, a reset button, and a usability pass over every screen. Added a live activity stream: the server pushes each event to the browser (server-sent events, with resume after a dropped connection), and a "live night" feeds real data pack rows through the normal intake one at a time. The ranking only announces a change when a district's own evidence moved it. The first version said "moved" every time a neighbour shifted, which was noise.
- [14:45] Usability pass using Nielsen's ten heuristics (the ux-audit checklist), plus real-time dashboard guidance: show how fresh the data is, keep alerts few and actionable, and don't animate for no reason. Found and fixed: a JavaScript error on the Crews tab; raw codes on Cases, Crews, Reports and System (`crew_lead_night`, `dma_id_hint + gazetteer`, ISO timestamps, a JSON block); the hero and the analyst desk counting "unclear" districts differently; one district showing as a crew trip and a desk check at once; and empty pages repeating the same message two or three times. 38 tests pass. Rebuilt Docker and checked the live flow in the container.

