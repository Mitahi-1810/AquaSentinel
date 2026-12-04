"""Load test for the prioritization API (and two secondary paths).

Closed-loop async workers (httpx) hammer each path at fixed concurrency for a fixed duration and record
latency percentiles, throughput and error rate. Results go to loadtest/results/<timestamp>.json and a
markdown table is printed (pasted into docs/LOADTEST.md).

  python loadtest/loadtest.py --base http://localhost:8000 --duration 15 --levels 10 25 50
"""
import argparse
import asyncio
import json
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

PATHS = [
    ("GET /api/queue (prioritization, cached ranking)", "GET", "/api/queue", None),
    ("GET /api/queue?fresh=1 (full roles+fusion recompute)", "GET", "/api/queue?fresh=true", None),
    ("GET /api/dma/{id} (evidence drill-down)", "GET", "/api/dma/DMA-GUL-014", None),
]


async def worker(client, method, url, stop_at, lat, errs):
    while time.perf_counter() < stop_at:
        t0 = time.perf_counter()
        try:
            r = await client.request(method, url)
            ok = r.status_code < 400
        except Exception:
            ok = False
        lat.append((time.perf_counter() - t0) * 1000)
        if not ok:
            errs.append(1)


def pct(xs, p):
    xs = sorted(xs)
    if not xs:
        return None
    k = (len(xs) - 1) * p / 100
    f, c = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * (k - f)


async def run_level(base, name, method, path, conc, duration):
    lat, errs = [], []
    limits = httpx.Limits(max_connections=conc, max_keepalive_connections=conc)
    async with httpx.AsyncClient(base_url=base, timeout=30, limits=limits) as client:
        await client.get("/health")
        stop_at = time.perf_counter() + duration
        t0 = time.perf_counter()
        await asyncio.gather(*[worker(client, method, path, stop_at, lat, errs) for _ in range(conc)])
        wall = time.perf_counter() - t0
    n = len(lat)
    return {"path": name, "concurrency": conc, "duration_s": round(wall, 1), "requests": n, "rps": round(n / wall, 1),
            "errors": len(errs), "error_rate_pct": round(100 * len(errs) / max(n, 1), 2),
            "p50_ms": round(pct(lat, 50), 1), "p95_ms": round(pct(lat, 95), 1), "p99_ms": round(pct(lat, 99), 1),
            "max_ms": round(max(lat), 1), "mean_ms": round(statistics.mean(lat), 1)}


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--duration", type=float, default=15)
    ap.add_argument("--levels", type=int, nargs="+", default=[10, 25, 50])
    ap.add_argument("--fresh-levels", type=int, nargs="+", default=[5, 10])
    a = ap.parse_args()
    results = []
    for name, method, path, _ in PATHS:
        levels = a.fresh_levels if "fresh" in path else a.levels
        for c in levels:
            r = await run_level(a.base, name, method, path, c, a.duration)
            results.append(r)
            print(f"{name:55s} c={c:<3} n={r['requests']:<6} rps={r['rps']:<7} p50={r['p50_ms']}ms p95={r['p95_ms']}ms p99={r['p99_ms']}ms errors={r['errors']} ({r['error_rate_pct']}%)", flush=True)
    out = Path(__file__).parent / "results"
    out.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    meta = {"base": a.base, "duration_s": a.duration, "run_at": stamp, "client": "httpx async closed-loop workers"}
    (out / f"loadtest_{stamp}.json").write_text(json.dumps({"meta": meta, "results": results}, indent=2))
    print("\n| Path | Concurrency | Requests | RPS | p50 ms | p95 ms | p99 ms | Errors |\n|---|---|---|---|---|---|---|---|")
    for r in results:
        print(f"| {r['path']} | {r['concurrency']} | {r['requests']} | {r['rps']} | {r['p50_ms']} | {r['p95_ms']} | {r['p99_ms']} | {r['errors']} ({r['error_rate_pct']}%) |")


if __name__ == "__main__":
    asyncio.run(main())
