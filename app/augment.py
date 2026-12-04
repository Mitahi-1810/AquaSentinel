"""History extension (required by section 12 of the brief).

For each DMA we generate HISTORY_DAYS of daily rows *before* its earliest starter row, anchored on that
first starter row's levels. Starter rows are never modified. Generated rows are stored with
source='generated' and exported to var/generated/ so the judges can inspect them.

Generator model (documented in docs/DATA_NOTE.md):
  consumption = c0 * weekday_factor * (1 + N(0, 1.2%))     (Friday and Saturday weekend dip)
  apparent_loss = (inflow0 - c0) * (1 + N(0, 6%))           (stays small and steady when nothing is wrong)
  inflow = consumption + apparent_loss
  night_flow = nf0 * (1 + AR(1) noise, sd 2.5%)             (kept below inflow/24)
  ~4% of days flagged 'estimated', 1 day 'interpolated'; two DMAs get one historical billing_batch
  artifact (labelled) so the baselines have to be robust to known false positives.
"""
import csv
import json
from datetime import timedelta

import numpy as np

from . import db
from .config import GENERATOR_SEED, HISTORY_DAYS, VAR_DIR
from .util import iso, parse_ts, utcnow

WEEKDAY_FACTOR = {0: 1.0, 1: 1.0, 2: 1.005, 3: 1.01, 4: 0.955, 5: 0.975, 6: 1.0}
HIST_BILLING_ARTIFACT = {"DMA-UTT-011": 12, "DMA-MOT-012": 20}  # days before the anchor


def generate_history(days=HISTORY_DAYS, seed=GENERATOR_SEED):
    anchors = db.query("""SELECT m.* FROM dma_metrics m JOIN (SELECT dma_id, MIN(ts) mts FROM dma_metrics
                          WHERE source LIKE 'starter:%' GROUP BY dma_id) f ON m.dma_id=f.dma_id AND m.ts=f.mts
                          WHERE m.source LIKE 'starter:%'""")
    rows = []
    for a in anchors:
        rng = np.random.default_rng(seed + sum(map(ord, a["dma_id"])))
        t0 = parse_ts(a["ts"])
        c0, nf0, in0 = a["metered_consumption_kl"], a["night_flow_kl_h"], a["inflow_kl"]
        loss0 = in0 - c0
        ar = 0.0
        est_days = set(rng.choice(np.arange(1, days + 1), size=max(1, days // 25), replace=False).tolist())
        interp_day = int(rng.integers(2, days))
        for k in range(days, 0, -1):
            ts = t0 - timedelta(days=k)
            cons = c0 * WEEKDAY_FACTOR[ts.weekday()] * (1 + rng.normal(0, 0.012))
            loss = loss0 * (1 + rng.normal(0, 0.06))
            inflow = cons + loss
            ar = 0.6 * ar + rng.normal(0, 0.025)
            nf = nf0 * (1 + ar)
            nf = min(nf, inflow / 24 * 0.95)
            flags, tag = ["ok"], None
            if k in est_days:
                flags = ["estimated"]
            if k == interp_day:
                flags = ["interpolated"]
            if HIST_BILLING_ARTIFACT.get(a["dma_id"]) == k:
                cons *= 1.32  # billing batch raises metered only; inflow unchanged
                flags, tag = ["billing_batch"], "billing_batch_artifact"
            rows.append({"dma_id": a["dma_id"], "ts": iso(ts), "metered_consumption_kl": round(cons, 1),
                         "night_flow_kl_h": round(nf, 2), "inflow_kl": round(inflow, 1),
                         "data_quality_flags": flags, "ground_truth_tag": tag})
    now = iso(utcnow())
    with db.tx() as conn:
        for r in rows:
            conn.execute("""INSERT INTO dma_metrics(dma_id,ts,metered_consumption_kl,night_flow_kl_h,inflow_kl,
                            data_quality_flags,ground_truth_tag,source,observed_ts,ingested_at)
                            VALUES(?,?,?,?,?,?,?,?,?,?)""",
                         (r["dma_id"], r["ts"], r["metered_consumption_kl"], r["night_flow_kl_h"], r["inflow_kl"],
                          json.dumps(r["data_quality_flags"]), r["ground_truth_tag"], "generated", r["ts"], now))
        conn.execute("INSERT INTO ingest_runs(ts,source,entity,accepted,rejected,generated) VALUES(?,?,?,?,?,?)",
                     (now, f"generator(seed={seed},days={days})", "dma_metrics", 0, 0, len(rows)))
        db.bump_data_version(conn)
    out = VAR_DIR / "generated"
    out.mkdir(exist_ok=True)
    with open(out / "dma_metrics_generated.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["dma_id", "ts", "metered_consumption_kl", "night_flow_kl_h", "inflow_kl", "data_quality_flags",
                    "ground_truth_tag", "source"])
        for r in rows:
            w.writerow([r["dma_id"], r["ts"], r["metered_consumption_kl"], r["night_flow_kl_h"], r["inflow_kl"],
                        "|".join(r["data_quality_flags"]), r["ground_truth_tag"] or "", "generated"])
    return len(rows)
