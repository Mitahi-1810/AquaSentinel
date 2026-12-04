# AquaSentinel: Water Loss & Leak Prioritization Command Platform

Decision support for a city water utility's control room (WASA-style). It fuses DMA meter data, pressure telemetry,
work orders and Bangla/English/Banglish citizen reports through four intelligence roles and a versioned fusion
policy. The output is a ranked, explained, confidence-scored investigation queue, a crew-constrained dispatch
proposal and human-owned cases with a full audit trail. When a feed goes stale, a model fails or the
database drops, it keeps running and tells the operator what it can no longer see.

> Help a coordinator choose the next crew safely, with evidence, while the system is still running.

What sets it apart:

- It is measured against what utilities use today. On 600 fresh simulated districts, the shipped model with a two-night confirmation rule found 96.8% of leaks against 66.8% for a fixed night-flow threshold, caught 90% of small leaks against 20%, and raised 3.3% false alarms against 7.3%. It did this on every seed we tried. See [docs/BENCHMARK.md](docs/BENCHMARK.md).
- It speaks the utility's language. Every ranked district carries an IWA water balance, an indicative leakage index (ILI) and the cost of waiting in taka per day. A regulator-ready CSV is one click away.
- It reaches the field. Crew leads get a phone-first, Bangla-first page with their jobs, the location and the same audited transitions. What they find flows back as the label a utility would retrain on.

## Quick start

### Option A: Docker (recommended; one command)
```bash
docker compose up --build
```
| Service | URL |
|---|---|
| Operator UI + API | http://localhost:8000 |
| API docs (OpenAPI) | http://localhost:8000/docs |
| Health / readiness | http://localhost:8000/health · http://localhost:8000/ready |
| Prometheus metrics | http://localhost:8000/metrics · Prometheus UI http://localhost:9090 |
| Grafana dashboard | http://localhost:3000 (anonymous viewer → dashboard "AquaSentinel") |

### Option B: no Docker
```bash
./run.sh            # creates .venv, installs pinned deps, trains the model if missing, serves on :8000
```
Prerequisites: Python ≥ 3.11 (tested on 3.12 and 3.14), ~300 MB of disk. CPU only; no GPU or internet needed at runtime.

### Option C: Kubernetes (kind / minikube / k3s)
```bash
docker build -t aquasentinel:1.0.0 . && kind load docker-image aquasentinel:1.0.0
kubectl apply -k deploy/k8s && kubectl port-forward svc/aquasentinel 8000:8000
```

## Loading the Data_Pack
Nothing to do: on first start, an empty database is bootstrapped automatically from `Data_Pack/samples/`:
schema-validated baseline load → 35-day labelled history generation → `invalid_ingest.csv` rejection test → seed cases from open work orders.
`Data_Pack` is baked into the image; mount a different one with `DATA_PACK=/path`.

| Action | UI | API | CLI |
|---|---|---|---|
| Reset to baseline | System → Reset | `POST /api/reset` | `python -m app.cli bootstrap` |
| Replay scenario A–E | System → Replay X | `POST /api/scenarios/{A..E}/replay` | `python -m app.cli replay B` |
| Ingest any file | Ingest → Upload | `POST /api/ingest/{entity}` (CSV or JSON) | `python -m app.cli ingest file.csv` |
| File watcher | drop CSV/JSON into `var/inbox/`, picked up within 3 s | | |
| Invalid-ingest test | System → Run invalid-ingest test | `POST /api/selftest/invalid-ingest` | |
| Holdout self-test | System → Holdout self-test | `POST /api/holdout-selftest` | `python -m app.cli holdout` |

## Confirming health
```bash
curl localhost:8000/health   # liveness
curl localhost:8000/ready    # DB + every intelligence role + loss model + ingest status + degraded DMAs
curl localhost:8000/metrics | grep aqua_
```

## Tests and load test
```bash
pip install -r requirements-dev.txt
python -m pytest -q tests                          # includes scenarios A to E, review gates, cache consistency and resilience
python loadtest/loadtest.py --base http://localhost:8000
```

## Deliverables (brief section 13)

| # | Required deliverable | Where |
|---|---|---|
| 1 | Working end-to-end application | `docker compose up --build -d`, then http://localhost:8000 (crew phone view at `/field`) |
| 2 | Setup and deployment instructions | This README: Quick start, Loading the Data_Pack, Confirming health; Kubernetes in `deploy/k8s/` |
| 3 | Architecture diagram (ingest → roles → fusion → app → monitoring) | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/figures/architecture.png](docs/figures/architecture.png) |
| 4 | Evidence for ≥3 intelligence roles and validation approach | [docs/VALIDATION.md](docs/VALIDATION.md), [docs/BENCHMARK.md](docs/BENCHMARK.md); the Model tab in the app |
| 5 | Operator UI: queue, map, cases, explanations | Tonight (queue, map, story-first detail with evidence), Cases (audit trail and CSV export), role homes for coordinator, NRW analyst and crew lead; screenshots in [docs/figures/](docs/figures/) |
| 6 | Data note and responsible-design note | [docs/DATA_NOTE.md](docs/DATA_NOTE.md), [docs/RESPONSIBLE_DESIGN.md](docs/RESPONSIBLE_DESIGN.md) (human review boundaries, privacy) |
| 7 | Observability evidence | `/ready`, `/metrics`, Prometheus :9090, Grafana :3000 ([docs/figures/grafana_dashboard.png](docs/figures/grafana_dashboard.png)), JSON logs with PII redaction |
| 8 | Resilience demonstration | [docs/RESILIENCE.md](docs/RESILIENCE.md); System tab fault switches (model down, database down, one role down); scenario C |
| 9 | Load-test method and results | [docs/LOADTEST.md](docs/LOADTEST.md), `loadtest/` |
| 10 | Live demonstration ready | [docs/JUDGE_GUIDE.html](docs/JUDGE_GUIDE.html), [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md), [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md); Go live and Reset demo buttons; sample files in `demo_ingest/` |

Recommended items also done: automated tests (39, including ingest, scenarios A to E, permissions, live stream and privacy), model and policy version in every API response, case audit CSV export.

## Documentation

The [improvement audit](handoff/HANDOFF_REPORT.md) compares the frozen baseline and release, including regressions and commands for an independent rerun.

| Doc | Contents |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Architecture diagram, data flow, the 4 roles, fusion policy, API, observability |
| [docs/VALIDATION.md](docs/VALIDATION.md) | Evidence for each role, model validation, scenario outcomes, holdout |
| [docs/BENCHMARK.md](docs/BENCHMARK.md) | Head-to-head against the night-flow threshold rule and CUSUM, scored on leaks found, false alarms and taka |
| [docs/DATA_NOTE.md](docs/DATA_NOTE.md) | Data note: ingest, quirks, history generation, assumptions, limitations |
| [docs/RESPONSIBLE_DESIGN.md](docs/RESPONSIBLE_DESIGN.md) | Responsible-design note: human review boundaries, safe wording, false positives |
| [docs/LOADTEST.md](docs/LOADTEST.md) | Load-test method and results (latency, errors) |
| [docs/RESILIENCE.md](docs/RESILIENCE.md) | Failure modes and how to demo each |
| [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | Live-demo run sheet for scenarios B and C |
| [docs/JOURNAL.md](docs/JOURNAL.md) | Build journal: every decision, dead end and fix |
| [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md) | The product explained from zero, screen by screen, with the demo story |
| [docs/JUDGE_GUIDE.html](docs/JUDGE_GUIDE.html) | One-page judge guide: demo path, scenario B and C, rubric map, privacy, Q&A |

## Repository layout
```
app/
  main.py            FastAPI app: API, UI, health, metrics, resilience handlers, inbox watcher
  ingest.py          schema-driven validation + rejection log
  augment.py         labelled history generator
  snapshot.py        consistent in-memory view per pipeline run
  roles/temporal.py  ① Temporal / NRW anomaly
  roles/hydraulic.py ② Hydraulic / stress
  roles/reports.py   ③ Citizen reports NLP (BN/EN/Banglish)
  roles/impact.py    ④ Impact ranker (LightGBM + NRW band + critical sites)
  fusion.py          versioned fusion policy (conflict, confidence, review_required, safe next step)
  optimizer.py       crew-constrained dispatch proposal (MILP)
  explain.py         evidence-bound EN + Bangla explanations
  cases.py           case state machine + audit
  scenarios.py       bootstrap, scenario A–E replay, holdout
  train.py           episode simulator + model training
  economics.py       IWA water balance, cost of waiting, people-equivalent
  benchmark.py       head-to-head against the threshold rule and CUSUM
  modelops.py        prediction log, out-of-range check, challenger, promotion gate, rollback
  permissions.py     who can do what (enforced by the API, mirrored in the UI)
  inbox.py           plain-language task list per role
  live.py            live activity stream (server-sent events) and the scripted live night
  util.py            helpers, including phone/email redaction
  static/            operator UI (vanilla JS, works offline)
deploy/              Prometheus, Grafana (provisioned dashboard), Kubernetes manifests
loadtest/            load-test script + raw results
tests/               pytest suite
```
