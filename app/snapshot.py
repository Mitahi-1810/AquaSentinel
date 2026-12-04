"""Loads one consistent, in-memory view of all data for a pipeline run, so every role sees the same state."""
import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime

from . import db
from .util import parse_ts


@dataclass
class Snapshot:
    as_of: datetime
    data_version: int
    dmas: dict
    metrics: dict              # dma_id -> list of daily observation dicts (sorted, de-duplicated by day)
    observations: dict         # dma_id -> raw rows incl. intraday point checks
    flag_overlays: dict        # dma_id -> list of {ts, flags, source}
    reports: list
    work_orders: list
    pressure_events: list
    sensors: dict              # dma_id -> list of sensor status
    sites: list
    crews: list
    landmarks: list
    global_ingest_status: str = "ok"
    extras: dict = field(default_factory=dict)


def _flags(s):
    try:
        return json.loads(s) if s else ["ok"]
    except json.JSONDecodeError:
        return [t for t in str(s).split("|") if t]


def load_snapshot():
    dmas = {d["dma_id"]: d for d in db.query("SELECT * FROM dma_master ORDER BY dma_id")}
    rows = db.query("SELECT * FROM dma_metrics ORDER BY dma_id, ts, id")
    observations, by_day = defaultdict(list), defaultdict(dict)
    for r in rows:
        r["data_quality_flags"] = _flags(r["data_quality_flags"])
        r["generated"] = r["source"] == "generated"
        observations[r["dma_id"]].append(r)
        day = r["ts"][:10]
        prev = by_day[r["dma_id"]].get(day)
        # A later ingest for the same day replaces the earlier one for analysis (originals are kept in observations)
        if prev is None or (r["ts"], r["id"]) >= (prev["ts"], prev["id"]):
            by_day[r["dma_id"]][day] = r
    metrics = {k: [v[d] for d in sorted(v)] for k, v in by_day.items()}
    overlays = defaultdict(list)
    for o in db.query("SELECT * FROM dma_flag_overlay ORDER BY ts"):
        overlays[o["dma_id"]].append({"ts": o["ts"], "flags": _flags(o["flags"]), "source": o["source"]})
    reports = db.query("SELECT * FROM citizen_reports ORDER BY ts")
    wos = db.query("SELECT * FROM work_orders ORDER BY opened_at")
    pes = db.query("SELECT * FROM pressure_events ORDER BY ts_start")
    sensors = defaultdict(list)
    for s in db.query("SELECT * FROM sensor_status"):
        sensors[s["dma_id"]].append(s)
    sites = db.query("SELECT * FROM critical_sites")
    crews = db.query("SELECT * FROM crews")
    landmarks = db.query("SELECT * FROM landmarks")

    stamps = [r["ts"] for r in rows if r["source"] != "generated"]
    stamps += [r["ts"] for r in reports] + [p["ts_start"] for p in pes] + [p["ts_end"] for p in pes if p["ts_end"]]
    stamps += [s["last_live_at"] for ss in sensors.values() for s in ss if s["last_live_at"]]
    stamps += [o["ts"] for oo in overlays.values() for o in oo]
    stamps += [w["closed_at"] for w in wos if w["closed_at"]]
    override = db.kv_get("as_of_override")
    as_of = parse_ts(override) if override else max(parse_ts(s) for s in stamps)
    return Snapshot(as_of=as_of, data_version=db.kv_get("data_version", 0), dmas=dmas, metrics=metrics,
                    observations=observations, flag_overlays=overlays, reports=reports, work_orders=wos,
                    pressure_events=pes, sensors=sensors, sites=sites, crews=crews, landmarks=landmarks,
                    global_ingest_status=db.kv_get("global_ingest_status", "ok"))
