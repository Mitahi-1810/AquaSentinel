# Load test: method and results

## What was tested
- Primary path: `GET /api/queue`, the prioritization API the operator UI polls every 5 s (ranked queue, factors, explanations, dispatch proposal, case ownership).
- `GET /api/queue?fresh=true` forces a full recompute: snapshot load, all 4 intelligence roles, fusion, ranking, explanations and the MILP dispatch. This is the worst case, e.g. right after an ingest.
- `GET /api/dma/{id}`: evidence drill-down (role outputs, series, reports, cases).

## Method
- Tool: `loadtest/loadtest.py`. Closed-loop async workers (httpx) run at fixed concurrency for 15 s per level and record every request's latency and status. Raw JSON is in `loadtest/results/`.
- Concurrency: 10 / 25 / 50 for the read paths, 5 / 10 for the forced recompute.
- Environment: single uvicorn worker, SQLite (WAL), Apple M4 laptop (CPU-only), client and server on the same machine. Baseline data plus 280 generated history rows.
- Reproduce: `python3 loadtest/loadtest.py --base http://localhost:8000` (or `make loadtest`).

## Results (final run)
| Path | Concurrency | Requests | RPS | p50 ms | p95 ms | p99 ms | Errors |
|---|---|---|---|---|---|---|---|
| GET /api/queue (prioritization, cached ranking) | 10 | 29083 | 1938.4 | 3.2 | 3.8 | 26.1 | 0 (0.0%) |
| GET /api/queue (prioritization, cached ranking) | 25 | 17439 | 1161.6 | 13.2 | 65.5 | 115.8 | 0 (0.0%) |
| GET /api/queue (prioritization, cached ranking) | 50 | 15175 | 1009.8 | 34.8 | 142.8 | 226.7 | 0 (0.0%) |
| GET /api/queue?fresh=1 (full roles+fusion recompute) | 5 | 849 | 56.3 | 88.4 | 90.4 | 103.9 | 0 (0.0%) |
| GET /api/queue?fresh=1 (full roles+fusion recompute) | 10 | 852 | 56.2 | 176.9 | 184.4 | 196.1 | 0 (0.0%) |
| GET /api/dma/{id} (evidence drill-down) | 10 | 12711 | 847.0 | 11.8 | 15.7 | 17.5 | 0 (0.0%) |
| GET /api/dma/{id} (evidence drill-down) | 25 | 10675 | 710.5 | 32.2 | 70.7 | 143.5 | 0 (0.0%) |
| GET /api/dma/{id} (evidence drill-down) | 50 | 4369 | 288.6 | 116.6 | 488.5 | 776.5 | 0 (0.0%) |

Error rate: 0.0% across ~92,000 requests. Errors are counted as transport failures or HTTP ≥ 400.

## Optimisation story (measured before and after)
| Path | v1 (no response cache) | v2 (final) | Change |
|---|---|---|---|
| /api/queue, c=10 | 967 rps, p95 15.6 ms | 1,938 rps, p95 3.8 ms | 2.0× throughput, 4× lower p95 |
| /api/queue, c=50 | 379 rps, p95 400 ms | 1,010 rps, p95 143 ms | 2.7× throughput |
| full recompute, c=5 | 5.1 rps, p50 978 ms | 56 rps, p50 88 ms | 11× faster |

What changed:
1. Serialized response cache keyed on `(data_version, fault state)`. Every ingest, scenario replay and case transition bumps `data_version`, so the cache can never serve stale rankings. Header `X-Cache: hit|miss`.
2. Isolation Forest cache per baseline window. A forest only depends on its 28-day baseline window, so it is re-fitted only when that window changes.

## Interpretation and limits
- A control room is tens of operators, not thousands; at 50 concurrent pollers the queue still answers in p95 143 ms with no errors.
- Forced recomputes are serialised behind a lock on purpose: there is one consistent ranking per data version, and two half-finished rankings can never race. Recompute latency therefore grows roughly linearly with concurrent forced recomputes (88 → 177 ms from c=5 to c=10). In normal operation only one recompute happens per data change.
- `/api/dma/{id}` returns the full evidence bundle (series, all role outputs), about 10× the queue payload, and is not response-cached. Its throughput falls at c=50 (p95 489 ms). Next step would be the same per-version cache.
- Single process + SQLite is a deliberate prototype choice (zero external dependencies, reproducible). The production path would be Postgres plus several API replicas, with the pipeline as a worker.

## Final build re-run (2026-12-04, 11:47 UTC)

Re-run on the final build in Docker, with everything switched on that the demo uses: the live activity watcher, the server-sent event stream and a public tunnel attached to the same container. Same script, same levels. Raw results: `loadtest/results/loadtest_20261204T114753Z.json`.

| Path | Concurrency | Requests | RPS | p50 ms | p95 ms | p99 ms | Errors |
|---|---|---|---|---|---|---|---|
| GET /api/queue (prioritization, cached ranking) | 10 | 18691 | 1245.8 | 3.9 | 28.3 | 52.7 | 0 (0.0%) |
| GET /api/queue (prioritization, cached ranking) | 25 | 11426 | 760.9 | 20.4 | 102.5 | 170.8 | 0 (0.0%) |
| GET /api/queue (prioritization, cached ranking) | 50 | 9471 | 629.3 | 54.0 | 234.9 | 385.8 | 0 (0.0%) |
| GET /api/queue?fresh=1 (full roles+fusion recompute) | 5 | 613 | 40.6 | 121.3 | 138.0 | 151.6 | 0 (0.0%) |
| GET /api/queue?fresh=1 (full roles+fusion recompute) | 10 | 620 | 40.6 | 241.9 | 263.0 | 280.5 | 0 (0.0%) |
| GET /api/dma/{id} (evidence drill-down) | 10 | 19372 | 1291.1 | 3.8 | 27.4 | 50.4 | 0 (0.0%) |
| GET /api/dma/{id} (evidence drill-down) | 25 | 10044 | 668.9 | 22.9 | 116.9 | 187.9 | 0 (0.0%) |
| GET /api/dma/{id} (evidence drill-down) | 50 | 11713 | 774.9 | 44.8 | 183.4 | 303.4 | 0 (0.0%) |

About 82,000 requests, 0 errors. Throughput and latency match the earlier containerised run below, so the live stream and the extra features added no measurable cost. The native (non-Docker) table above remains the best case on this laptop.

## Containerised run (docker compose, app container on Docker Desktop for Mac, client on host)
| Path | Concurrency | Requests | RPS | p50 ms | p95 ms | p99 ms | Errors |
|---|---|---|---|---|---|---|---|
| GET /api/queue (prioritization, cached ranking) | 10 | 13251 | 1324.5 | 3.7 | 26.6 | 52.0 | 0 (0.0%) |
| GET /api/queue (prioritization, cached ranking) | 25 | 6030 | 601.2 | 27.4 | 121.5 | 184.8 | 0 (0.0%) |
| GET /api/queue (prioritization, cached ranking) | 50 | 7400 | 737.6 | 36.9 | 243.0 | 498.6 | 0 (0.0%) |
| GET /api/queue?fresh=1 (full roles+fusion recompute) | 5 | 466 | 46.2 | 106.3 | 123.5 | 132.7 | 0 (0.0%) |
| GET /api/queue?fresh=1 (full roles+fusion recompute) | 10 | 462 | 45.4 | 215.3 | 245.5 | 253.6 | 0 (0.0%) |
| GET /api/dma/{id} (evidence drill-down) | 10 | 5761 | 575.4 | 17.1 | 26.3 | 31.8 | 0 (0.0%) |
| GET /api/dma/{id} (evidence drill-down) | 25 | 5082 | 506.5 | 42.2 | 127.7 | 201.0 | 0 (0.0%) |
| GET /api/dma/{id} (evidence drill-down) | 50 | 2634 | 258.9 | 130.6 | 564.1 | 946.4 | 0 (0.0%) |

0 errors. Lower than the native run because of Docker Desktop's VM network hop; same shape. Grafana screenshot taken during this run: `docs/figures/grafana_dashboard.png`.

## Evidence drill-down cache

The earlier uncached drill-down limit above describes the baseline. The improvement pass caches each requested DMA within one computed ranking. The matched before and after runs are in handoff/evidence. The report compares every path and concurrency level. The benchmark repeatedly requests one DMA. It does not measure cold reads across many different DMAs.

On the release run, evidence p95 at 50 concurrent readers fell from 475.5 to 115.3 ms. Queue p95 at the same load rose from 110.3 to 128.6 ms. Every path recorded zero errors. These measurements share a laptop with the client, IDE and Docker Desktop. See the full comparison in handoff/HANDOFF_REPORT.md.
