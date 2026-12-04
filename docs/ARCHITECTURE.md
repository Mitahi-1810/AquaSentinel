# Architecture

![Architecture](figures/architecture.svg)

```mermaid
flowchart LR
  subgraph Sources
    M[DMA metrics CSV]:::s
    P[Pressure events + feed status JSON]:::s
    W[Work orders + updates]:::s
    R[Citizen reports BN/EN/Banglish]:::s
    X[Master data: DMAs, sites, crews, gazetteer]:::s
  end
  subgraph Ingest
    V[Schema validation\njsonschema + UTC + DMA FK]
    J[(Rejects log)]
    G[History generator\nlabelled source=generated]
  end
  DB[(SQLite WAL\nmetrics · reports · WOs · cases · audit)]
  subgraph Intelligence["Intelligence roles (isolated, each can fail alone)"]
    T[① Temporal / NRW anomaly\nrobust baseline · CUSUM · Theil-Sen · IsolationForest · pattern attribution]
    H[② Hydraulic / stress\npressure vs demand · feed freshness · WO age/SLA · learned weights]
    N[③ Citizen reports NLP\nlang re-detect · symptoms+negation · gazetteer · TF-IDF dedup · echo detection]
    I[④ Impact ranker\nLightGBM P loss · NRW band · critical sites 400 m · population · SLA]
  end
  F{{Fusion policy layer\nconflict rules · confidence caps · review_required · frozen rank · fallback ranker}}
  O[Crew optimizer\nMILP, proposal only]
  E[Explainer\nEN + Bangla, evidence-bound]
  UI[Operator UI\nqueue · map · evidence · cases · audit]
  C[Case workflow\nstate machine + audit]
  MON[Observability\n/health /ready /metrics · JSON logs · Prometheus · Grafana]
  M & P & W & R & X --> V --> DB
  V --> J
  G --> DB
  DB --> T & H & N
  T --> H
  T & H & N --> I
  T & H & N & I --> F --> O & E --> UI
  UI <--> C <--> DB
  F -. events .-> MON
  V -. ingest metrics .-> MON
  C -. case events .-> MON
```

## Data flow (one pipeline run)
1. Ingest (CSV / JSON via API, CLI or inbox watcher): each row is coerced by schema type, validated against the Data_Pack
   JSON schema, checked for strict UTC timestamps and a known `dma_id`. Accepted rows bump `data_version`; rejected rows go to
   `ingest_rejects` and a JSON log line (`aqua_ingest_rows_total{outcome="rejected"}`).
2. Snapshot: one consistent in-memory view (daily series de-duplicated by day, flag overlays, sensors, reports, WOs).
   The simulation clock `as_of` is the newest observed timestamp.
3. Roles run in isolation (`pipeline._run_role`). An exception or an injected fault marks that role down and the rest continue.
4. Fusion per DMA turns the role outputs into a priority score, confidence, review_required, hypotheses, conflicts, a safe next step,
   alternatives and human decisions.
5. Ranking → explanations → dispatch MILP. The result is cached per `(data_version, fault state)` and persisted as the last-good
   snapshot for DB-down mode.

## The four intelligence roles
| Role | Module | Techniques | Output used by fusion |
|---|---|---|---|
| ① Temporal / NRW anomaly | `roles/temporal.py` | Per-DMA robust 28-day baseline (median/MAD, 3-day guard band, excludes billing_batch/stale rows); night-flow uplift and robust z; apparent-loss balance; CUSUM (k=0.5, h=4) onset; Theil-Sen trend; Isolation Forest on [night flow, loss, consumption, inflow]; pattern attribution physical_loss / billing_artifact / demand_surge | score, patterns + evidence, freshness caveats, confidence |
| ② Hydraulic / stress | `roles/hydraulic.py` | Pressure events (severity, kPa deficit vs 180 kPa nominal, decay); pressure vs demand (drop during a demand surge is discounted); WO type/age/SLA; feed freshness per sensor; logistic weights learned on simulated episodes | score, feed status, frozen_at, WO urgency |
| ③ Citizen reports NLP | `roles/reports.py` | Unicode/digit normalisation; script + Banglish-lexicon language re-detection; trilingual symptom lexicon with negation; landmark→DMA via hint / gazetteer / lat-lon with ambiguity flagging; dedup = explicit + TF-IDF char 2–4-gram cosine + cross-lingual social-echo rule; channel credibility; *effective independent reports* | score, amplified flag, unique counts, evidence |
| ④ Impact ranker | `roles/impact.py` | LightGBM P(physical loss) on 17 cross-role features (no data-quality features, see VALIDATION); per-item SHAP-style contributions; NRW band = balance delta vs 0.7 × night-flow excess × 24 h; critical sites within 400 m; population; SLA | P(loss), impact score, NRW band, sites |
| + Optimizer | `optimizer.py` | scipy `milp` (HiGHS): maximise Σ priority × crew-type match − zone penalty, subject to crew capacity and one crew per item | proposal only |
| + Explainer | `explain.py` | Templates bound to stored fields, EN + Bangla. No free-text generation, so nothing can be invented | brief card, Bangla alert |

## Fusion policy (`fusion.py`, version `fusion-policy-1.4`)
Priority score (0–100) = Σ weight × factor, every factor shown in the UI:

| Factor | Weight | Source |
|---|---|---|
| Loss likelihood | 0.40 | LightGBM P(loss), or the fallback ranker; report-driven items use a bounded suspicion ≤ 0.45 × citizen signal |
| Impact | 0.25 | NRW band, critical sites, population, SLA (×0.3 for a billing artifact) |
| Citizen signal | 0.15 | Effective independent reports (×0.6 if amplified) |
| Hydraulic stress | 0.10 | Role ② (×0.5 if feed stale) |
| Urgency | 0.10 | WO SLA / age |

Conflict rules
| Situation | Policy response |
|---|---|
| Reports spike, SCADA flat | hypothesis `report_driven_unverified`; action verification-first; hydraulic confidence ×0.6; confidence cap 0.55; review_required |
| Billing artifact (metered ↑, inflow flat, balance < 0) | balance channel ignored for leak scoring; impact ×0.3; action desk review, no field dispatch; review_required |
| Pressure drop during demand surge | pressure evidence discounted; leak attribution relies on night flow / unbilled water |
| Leak + demand surge | multi-cause narrative; leak component ranked on the unbilled excess |
| Pressure feed stale / offline | rank frozen at the last-good score from before the feed went stale; confidence cap 0.50 / 0.35; action sensor check + manual reading |
| Metrics flagged stale / older than 36 h | last readings kept with their original observation timestamp; cap 0.45 / ×0.5 |
| Signals pre-date a confirmed repair | retired; rank refreshed on post-repair data |
| A role is down | fuse the rest; gap surfaced; confidence × 0.85 per gap; review_required |
| Loss model down | fallback ranker (temporal 0.55, hydraulic 0.25, reports 0.20); cap 0.60; review_required |

Confidence = weighted mean of role confidences × agreement factor × 0.85 per hard conflict × 0.85 per gap, then caps.
Band: high ≥ 0.75, medium ≥ 0.5, low < 0.5. review_required if confidence < 0.6, any hard conflict, a gap, the fallback,
an artifact or amplification. No item is ever auto-dispatched: assigning a review_required case returns HTTP 428 unless a
human sets `confirm_review=true`.

## Water economics (`economics.py`)

After fusion, each item gets an economics block that leaves the rank unchanged:

- water balance: system input, billed metered consumption, NRW in kL and %; a billing-distorted day falls back to the baseline balance;
- IWA indicators: UARL, ILI upper bound, World Bank Institute band (A to D for developing countries), with a validity flag;
- the current event: excess kL per day over the DMA's own baseline, cost of waiting in taka per day, people-equivalent, days running, water lost so far and crew-shift payback.

`city_summary` adds these up for the KPI strip. `GET /api/report/water-balance` (JSON or `?format=csv`) gives the per-DMA table for utility managers and the regulator. Assumptions and sources are in the data note.

## Field loop

`/field` is a phone-first page for crew leads, Bangla by default. It lists the cases assigned to the selected crew, the incident location with a maps link, nearby critical sites, the Bangla alert, and the next legal transitions (accept, start, resolve with an outcome, escalate). It calls the same case API with `X-Actor-Role: crew_lead`, so every step lands in the audit trail. `GET /api/outcomes` reads the resolutions back as a hit rate and a list of prediction-versus-finding pairs. That is the labelled history a utility would retrain on.

## Model operations (`modelops.py`)

The loss model has a lifecycle, not just a file.

- **Prediction log.** Every pipeline run writes one row per district to `prediction_log`: time, data version, model version, P(loss), score, confidence, rank, the exact feature vector and any out-of-range features.
- **Out-of-distribution check.** Training-time 0.5 and 99.5 percentiles per feature are stored in `app/models/feature_ranges.json`. A value outside them is flagged on the queue item (`ood`), in the impact role's evidence, and in the Prometheus gauge `aqua_model_ood_items`.
- **Labels from the field.** A resolved case is joined to the last prediction made for that district before the resolution. Leak outcomes count as 1, no-fault outcomes as 0.
- **Challenger.** `POST /api/models/challenger` (NRW analyst or coordinator) trains LightGBM on 4,000 fresh simulated episodes plus every field label at weight 25, saves it under `var/model_registry/<version>/`, and scores champion and challenger on the same held-out set (1,000 episodes, seed 4242) and the same benchmark (300 districts, seed 777).
- **Gate.** Promotion needs all four: AUC not lower by more than 0.005, benchmark false alarms not higher by more than 1 point, recall not lower by more than 1 point, net value not lower by more than 2%. A failed gate returns 409.
- **Promote and rollback.** Both are explicit human actions, written to the audit log with entity type `model`, and both invalidate the ranking cache so the next run uses the new model. Reset returns to the shipped model.

## Benchmark

`python -m app.benchmark` replays 600 fresh simulated districts day by day through the night-flow threshold rule, CUSUM, the temporal role and the loss model, and scores them on leaks found within 7 days, false alarms and net taka value. See [BENCHMARK.md](BENCHMARK.md).

## Case workflow
`new → assigned → acknowledged → in_progress → resolved → closed`, plus `escalated` and `false_positive` (analyst/coordinator only).
Illegal jumps return 409. Each transition writes `audit_log` (wall time, simulation time, actor, role, from→to, owner, crew, note).
WO updates (scenario E) merge by `wo_id`, preserve `assignee_role`, and cascade the linked case through the legal path to `closed`.
Audit export: `GET /api/audit/export` (CSV).

## Observability
- `/health` (liveness), `/ready` (DB, each role, loss model, ingest status, degraded DMAs; 503 if DB down).
- `/metrics` (Prometheus): request count/latency per route, ingest accepted/rejected per entity, role runs/latency/up, fusion
  fresh vs cached and latency, review_required count, degraded DMAs, case transitions, cached snapshots served.
- JSON logs (`var/logs/app.jsonl` + stdout) with PII redaction (BD phone numbers in Latin and Bangla digits, emails). Fusion
  decisions, case audits, ingest runs, rejections, scenario replays and fault changes are all logged.
- Grafana dashboard provisioned from `deploy/grafana/dashboards/aquasentinel.json` (12 panels).
- Every response carries `X-Policy-Version`; `/api/system` exposes policy, model version and model metrics.

## Key thresholds and assumptions
| Parameter | Value | Why |
|---|---|---|
| Baseline window / guard band | 28 d / 3 d | brief's example uses 28 d; the guard stops a slow leak contaminating its own baseline |
| Stale feed | > 30 min since `last_live_at` | operational norm for SCADA pressure |
| Stale metrics | > 36 h | daily rows; one missed day is tolerated |
| Critical-site radius | 400 m | brief example |
| Report cluster window | 6 h (signal decays over 12 h, 24 h horizon) | brief example "7 reports in 6 h" |
| Pressure nominal | 180 kPa | assumption; only relative deficit is used |

## Limitations
- Single process + SQLite: one writer by design; scale-out would mean Postgres + a worker queue.
- The loss model is trained on simulated episodes that follow the README's signatures; real-world calibration would need labelled
  utility history.
- Gazetteer-based location is only as good as the alias list; unknown landmarks are flagged for review, not guessed.
- Geometry exists for only 2 of 8 DMAs; the map uses centroids elsewhere.

DMA detail responses reuse their encoded JSON while the pipeline returns the same computed ranking object. A new computation replaces the cache, including forced runs and fault changes. Only known DMAs get entries. Each worker holds at most one body per DMA in the retained generation. A process-local lock covers lookups and fills.
