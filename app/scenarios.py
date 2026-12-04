"""Bootstrap, scenario replay (A–E), invalid-ingest test and holdout self-test.
Available through the CLI (python -m app.cli ...), the API (POST /api/scenarios/{id}/replay) and the inbox file watcher."""
import json
from pathlib import Path

from jsonschema import Draft202012Validator

from . import augment, cases, db, ingest, pipeline
from .config import DATA_PACK
from .logging_setup import log_event, log_warn
from .roles import impact, temporal
from .util import iso, parse_ts, utcnow

SCEN = DATA_PACK / "scenarios"
SCENARIOS = {
    "A": {"name": "Billing-cycle consumption spike", "folder": "scenario_a_billing_spike",
          "expect": "JTR-002 classified as billing artifact, not a leak: desk review, low confidence of loss"},
    "B": {"name": "Report flood, stable DMA metrics", "folder": "scenario_b_report_flood",
          "expect": "DHN-003 report-driven suspicion, dedup collapses 10 → few unique, verification-first, review_required"},
    "C": {"name": "Stale / delayed pressure ingest", "folder": "scenario_c_stale_pressure",
          "expect": "GUL-014 stale and MDP-007 offline go to degraded mode, rank frozen, confidence capped; DHN-003 stays live"},
    "D": {"name": "Heat demand + real leak", "folder": "scenario_d_combined_stress",
          "expect": "MDP-007 multi-cause narrative: demand surge AND leak"},
    "E": {"name": "Work order closed, metrics normalize", "folder": "scenario_e_case_closure",
          "expect": "WO-8831 closed with owner preserved and audit; GUL-014 normalizes; rank refreshes"},
}


def bootstrap(reset=True):
    db.init_schema(reset=reset)
    import time as _t
    db.kv_set("data_version", int(_t.time() * 1000))  # monotonic across resets, so response caches can never serve pre-reset data
    res = ingest.load_baseline()
    n_gen = augment.generate_history()
    db.kv_set("global_ingest_status", "ok")
    db.kv_set("last_good_scores", {})
    db.kv_set("replayed", [])
    cases.seed_from_work_orders()
    from . import modelops
    modelops.restore_active()  # a reset returns to the shipped model, so scenario replays stay reproducible
    pipeline.invalidate()
    inv = ingest.ingest_csv_file("dma_metrics", DATA_PACK / "samples" / "invalid_ingest.csv", source="samples/invalid_ingest.csv")
    log_event("bootstrap", "baseline loaded", generated_rows=n_gen, invalid_rejected=inv["rejected"])
    pipeline.compute(force=True)
    return {"baseline": [{k: r[k] for k in ("entity", "source", "accepted", "rejected")} for r in res],
            "generated_history_rows": n_gen, "invalid_ingest_test": inv}


def _rank_map(result):
    return {it["dma_id"]: {"rank": it["rank"], "score": it["priority_score"], "confidence": it["confidence"],
                           "band": it["confidence_band"], "action": it["action"], "review_required": it["review_required"],
                           "hypotheses": it["hypotheses"]} for it in result["items"]}


def _validate_json(entity, obj):
    s, v = ingest.schema(entity)
    errs = [f"{'/'.join(map(str, e.path)) or '(root)'}: {e.message}" for e in v.iter_errors(obj)]
    return errs


def apply_pressure_feed_status(obj, source):
    errs = _validate_json("pressure_feed_status", obj)
    known = ingest.known_dma_ids()
    for s in obj.get("sensors", []):
        if s.get("dma_id") not in known:
            errs.append(f"sensors: unknown DMA {s.get('dma_id')}")
        try:
            parse_ts(s.get("last_live_at"))
        except ValueError:
            errs.append(f"sensors: invalid last_live_at {s.get('last_live_at')!r}")
    if errs:
        with db.tx() as c:
            c.execute("INSERT INTO ingest_rejects(ts,source,entity,row_num,raw,errors) VALUES(?,?,?,?,?,?)",
                      (iso(utcnow()), source, "pressure_feed_status", 0, json.dumps(obj)[:4000], json.dumps(errs)))
        log_warn("ingest", "pressure_feed_status rejected", errors=errs)
        return {"accepted": 0, "rejected": 1, "errors": errs}
    now = iso(utcnow())
    with db.tx() as c:
        for s in obj["sensors"]:
            c.execute("""INSERT INTO sensor_status(sensor_id,dma_id,feed_status,last_live_at,updated_at,source) VALUES(?,?,?,?,?,?)
                         ON CONFLICT(sensor_id) DO UPDATE SET feed_status=excluded.feed_status, last_live_at=excluded.last_live_at,
                         updated_at=excluded.updated_at, source=excluded.source""",
                      (s["sensor_id"], s["dma_id"], s["feed_status"], iso(parse_ts(s["last_live_at"])), now, source))
            c.execute("UPDATE pressure_events SET feed_status=? WHERE sensor_id=?", (s["feed_status"], s["sensor_id"]))
        for o in obj["dma_metric_overlay"]:
            # flags only: last known readings and their original observation timestamps are retained
            c.execute("INSERT INTO dma_flag_overlay(dma_id,ts,flags,source) VALUES(?,?,?,?)",
                      (o["dma_id"], iso(parse_ts(o["ts"])), json.dumps(o["data_quality_flags"]), source))
        db.kv_set("global_ingest_status", obj["global_ingest_status"], c)
        c.execute("INSERT INTO ingest_runs(ts,source,entity,accepted,rejected) VALUES(?,?,?,?,?)",
                  (now, source, "pressure_feed_status", len(obj["sensors"]) + len(obj["dma_metric_overlay"]), 0))
        db.bump_data_version(c)
    log_event("ingest", "pressure feed status applied", sensors=len(obj["sensors"]), overlays=len(obj["dma_metric_overlay"]),
              global_status=obj["global_ingest_status"])
    return {"accepted": len(obj["sensors"]) + len(obj["dma_metric_overlay"]), "rejected": 0}


def apply_work_order_update(obj, source, actor="system:scenario", actor_role="system"):
    errs = _validate_json("work_order_update", obj)
    wo = db.query_one("SELECT * FROM work_orders WHERE wo_id=?", (obj.get("wo_id"),))
    if wo is None:
        errs.append(f"unknown wo_id {obj.get('wo_id')!r}")
    if obj.get("closed_at"):
        try:
            parse_ts(obj["closed_at"])
        except ValueError:
            errs.append("closed_at: invalid timestamp")
    if errs:
        with db.tx() as c:
            c.execute("INSERT INTO ingest_rejects(ts,source,entity,row_num,raw,errors) VALUES(?,?,?,?,?,?)",
                      (iso(utcnow()), source, "work_order_update", 0, json.dumps(obj), json.dumps(errs)))
        return {"accepted": 0, "rejected": 1, "errors": errs}
    with db.tx() as c:
        c.execute("""UPDATE work_orders SET status=?, closed_at=COALESCE(?,closed_at), resolution_code=COALESCE(?,resolution_code),
                     notes=COALESCE(?,notes), updated_at=? WHERE wo_id=?""",
                  (obj["status"], obj.get("closed_at"), obj.get("resolution_code"), obj.get("notes"), iso(utcnow()), obj["wo_id"]))
        cases.audit(c, "work_order", obj["wo_id"], "status_change", actor, actor_role, wo["status"], obj["status"],
                    {"closed_at": obj.get("closed_at"), "resolution_code": obj.get("resolution_code"), "notes": obj.get("notes"),
                     "assignee_role_preserved": wo["assignee_role"], "source": source}, sim_ts=obj.get("closed_at"))
        linked = c.execute("SELECT * FROM cases WHERE wo_id=?", (obj["wo_id"],)).fetchall()
        for case in linked:
            if obj["status"] == "closed" and case["status"] != "closed":
                path = {"new": ["assigned", "acknowledged", "in_progress", "resolved", "closed"],
                        "assigned": ["acknowledged", "in_progress", "resolved", "closed"],
                        "acknowledged": ["in_progress", "resolved", "closed"], "in_progress": ["resolved", "closed"],
                        "escalated": ["resolved", "closed"], "resolved": ["closed"]}.get(case["status"], [])
                for st in path:
                    cases.transition(case["case_id"], st, actor, actor_role, conn=c, sim_ts=obj.get("closed_at"),
                                     assigned_to=case["assigned_to"] or wo["assignee_role"] or "field crew",
                                     note=f"auto-synced from {obj['wo_id']} closure ({obj.get('resolution_code')})",
                                     confirm_review=True, resolution=obj.get("resolution_code") if st in ("resolved", "closed") else None)
        db.bump_data_version(c)
    return {"accepted": 1, "rejected": 0, "linked_cases": [r["case_id"] for r in linked]}


def replay(sid, actor="system:scenario"):
    sid = sid.upper()
    if sid not in SCENARIOS:
        raise KeyError(sid)
    before = _rank_map(pipeline.compute())
    folder = SCEN / SCENARIOS[sid]["folder"]
    results = []
    src = f"scenario:{sid}"
    if sid == "B":
        results.append(ingest.ingest_csv_file("citizen_reports", folder / "citizen_reports_burst.csv", source=src))
        results.append(ingest.ingest_csv_file("dma_metrics", folder / "dma_metrics_overlay.csv", source=src))
    elif sid == "C":
        results.append(apply_pressure_feed_status(json.loads((folder / "pressure_feed_status.json").read_text()), src))
    elif sid == "E":
        results.append(apply_work_order_update(json.loads((folder / "work_order_update.json").read_text()), src))
        results.append(ingest.ingest_csv_file("dma_metrics", folder / "dma_metrics_normalize.csv", source=src))
    else:
        results.append(ingest.ingest_csv_file("dma_metrics", folder / "dma_metrics_overlay.csv", source=src))
    replayed = db.kv_get("replayed", []) or []
    db.kv_set("replayed", replayed + [sid])
    after_res = pipeline.compute()
    after = _rank_map(after_res)
    changes = []
    for dma, a in after.items():
        b = before.get(dma, {})
        if b != a:
            changes.append({"dma_id": dma, "before": b, "after": a})
    changes.sort(key=lambda x: x["after"]["rank"])
    log_event("scenario", "scenario replayed", scenario=sid, changes=len(changes))
    db.add_event("scenario_replay", {"scenario": sid, "changes": changes})
    return {"scenario": sid, **SCENARIOS[sid], "ingest": [{k: v for k, v in r.items() if k != "rejections"} | ({"rejections": r["rejections"]} if r.get("rejections") else {}) for r in results],
            "as_of": after_res["as_of"], "changes": changes}


def holdout_selftest(apply=False):
    """Apply holdout_injection.csv as partial input. Missing fields are supplied (documented):
    consumption = last known; inflow = last known + max(0, Δnight_flow × 24) (night excess persists all day); flags=estimated."""
    import csv
    rows = list(csv.DictReader(open(DATA_PACK / "samples" / "holdout_injection.csv", encoding="utf-8")))
    snap_res = pipeline.compute()
    from .snapshot import load_snapshot
    snap = load_snapshot()
    out = []
    for r in rows:
        dma = r["dma_id"]
        series = [{"ts": m["ts"], "cons": m["metered_consumption_kl"], "nf": m["night_flow_kl_h"], "inflow": m["inflow_kl"],
                   "flags": m["data_quality_flags"], "generated": m["generated"], "observed_ts": m["observed_ts"]} for m in snap.metrics[dma]]
        last = series[-1]
        nf = float(r["night_flow_kl_h"])
        rec = {"ts": r["ts"], "cons": last["cons"], "nf": nf, "inflow": round(last["inflow"] + max(0.0, (nf - last["nf"]) * 24), 1),
               "flags": ["estimated"], "generated": False, "observed_ts": r["ts"]}
        t = temporal.analyze_series(series + [rec], parse_ts(r["ts"]))
        fv = impact.feature_vector(t, {}, {})
        try:
            p, _ = impact.predict_loss(fv)
        except Exception:
            p = None
        pred = "physical_leak_onset" if (p if p is not None else t["score"]) >= 0.5 else "ok"
        out.append({"dma_id": dma, "ts": r["ts"], "night_flow_kl_h": nf, "supplied": {"metered_consumption_kl": rec["cons"], "inflow_kl": rec["inflow"]},
                    "temporal_score": t["score"], "nf_uplift_pct": t["day"]["nf_uplift_pct"], "model_p_loss": p,
                    "predicted": pred, "ground_truth": r["ground_truth_tag"], "correct": pred == r["ground_truth_tag"]})
        if apply:
            ingest.ingest_records("dma_metrics", [{"dma_id": dma, "ts": r["ts"], "metered_consumption_kl": rec["cons"],
                                                   "night_flow_kl_h": nf, "inflow_kl": rec["inflow"], "data_quality_flags": ["estimated"]}],
                                  source="holdout_injection(completed)")
    return {"results": out, "accuracy": sum(o["correct"] for o in out) / len(out), "applied": apply,
            "note": "ground_truth_tag used for offline scoring only, never fed to ranking"}
