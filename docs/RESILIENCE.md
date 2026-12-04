# Resilience: failure modes and demos

All faults can be injected live from System & Resilience in the UI (or `POST /api/admin/faults`), and every one is covered by an automated test.

| Condition | Behaviour | How to demo | Evidence |
|---|---|---|---|
| Model service unavailable | Fallback ranker (temporal 0.55 / hydraulic 0.25 / reports 0.20); `ranker=fallback-weighted-1.0`; every item review_required; confidence ≤ 0.60; banner | tick "Loss model service down" | `/ready` → `role:loss_model: model service unavailable`; `aqua_role_up` |
| One role down | Remaining roles fused; `role_gaps` on every item; confidence × 0.85; review_required; red role tile and pill | tick e.g. "Reports NLP" | `/ready`, role pills, `aqua_role_runs_total{outcome="down"}` |
| DB unavailable | `GET /api/queue` serves the last cached ranking snapshot (HTTP 200, `mode=read_only_cached`, header `X-Degraded: cached-snapshot`); writes return 503 + Retry-After; red banner; SQLite busy errors are retried with backoff | tick "Database down" | `aqua_cached_snapshot_served_total`, `/ready` → 503 |
| Invalid ingest | Row-level reject with reasons, stored in `ingest_rejects` and logged; valid rows in the same file still load | System → "Run invalid-ingest test", or upload a bad CSV | Ingest tab, `aqua_ingest_rows_total{outcome="rejected"}` |
| Low confidence | review_required; assignment blocked (HTTP 428) until a human confirms review; nothing is ever auto-dispatched | try to assign DHN-003 after scenario B | audit shows `confirm_review=true` |
| Stale / offline feed (per DMA) | degraded mode for that DMA only; rank frozen at last live; confidence capped; sensor-check action | replay C | banner, chips, `aqua_queue_degraded_dmas` |
| Malformed scenario JSON | rejected and logged as a whole (schema + DMA + timestamp checks) | drop a bad JSON into `var/inbox/` | moved to `var/inbox/rejected/` |
| Live stream blocked by a proxy | The page falls back from server-sent events to asking `/api/live` every 2 s; the activity panel and queue keep updating | open the app through a tunnel or proxy | Live activity panel keeps moving |
| Two screens flipping switches | A fault switch changes only the one setting pressed, on top of the server's current state, so screens cannot undo each other | flip switches from two browsers | `/api/system` faults |
| Process crash | Docker `restart: unless-stopped` + healthcheck; k8s liveness/readiness probes; state persists in a volume | `docker kill` the app | compose restarts it |

If ranking raises an exception, readiness returns HTTP 503 with the pipeline error. Liveness remains available. A working fallback ranker still returns HTTP 200 with degraded status. The readiness regression test exercises failure, recovery and fallback.

The fallback queue is written to a temporary file beside the previous snapshot. A rename publishes the complete file. Readers already using the previous snapshot can finish reading it. A failed write or rename leaves that snapshot available and emits a pipeline warning. A crash before rename can leave a temporary file on disk.
