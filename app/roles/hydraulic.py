"""ROLE 2: Hydraulic / stress.

Hybrid rules + learned weights:
  * pressure events: severity, kPa deficit against a 180 kPa service nominal (assumption, documented), active or recent;
  * pressure vs demand: a pressure drop with flat demand supports a leak, while a drop during a demand surge is
    explained by demand and lowers leak attribution;
  * open work orders: age, SLA hours remaining, type (suspected_leak supports physical loss);
  * feed freshness per sensor (live / stale / offline, minutes since last_live_at). Stale or offline feeds
    cut this role's confidence and freeze the pressure-derived inputs at last_live_at.
Weights are learned by logistic regression on simulated episodes (app/train.py); defaults are used if absent.
"""
import json

import numpy as np

from ..config import MODEL_DIR, STALE_FEED_MINUTES
from ..util import clamp, fmt_age, parse_ts

NOMINAL_KPA = 180.0
SEV_W = {"low": 0.3, "medium": 0.6, "high": 0.9}
DEFAULT_WEIGHTS = {"bias": -2.2, "pressure": 2.6, "unexplained": 1.6, "wo_leak": 1.1, "wo_age": 0.6}


def load_weights():
    try:
        with open(MODEL_DIR / "hydraulic_weights.json") as f:
            return json.load(f)["weights"], "learned"
    except Exception:
        return DEFAULT_WEIGHTS, "default"


def feed_state(snap, dma_id):
    sensors = snap.sensors.get(dma_id, [])
    if not sensors:
        return {"status": "no_sensor", "last_live_at": None, "minutes_since_live": None, "sensors": []}
    worst, details = "live", []
    order = {"live": 0, "stale": 1, "offline": 2}
    last_live = None
    for s in sensors:
        status = s["feed_status"] or "live"
        mins = None
        if s["last_live_at"]:
            ll = parse_ts(s["last_live_at"])
            mins = (snap.as_of - ll).total_seconds() / 60
            last_live = ll if last_live is None or ll < last_live else last_live
            if status == "live" and mins > STALE_FEED_MINUTES:
                status = "stale"
        details.append({"sensor_id": s["sensor_id"], "feed_status": status, "last_live_at": s["last_live_at"],
                        "minutes_since_live": round(mins) if mins is not None else None})
        if order[status] > order[worst]:
            worst = status
    mins = (snap.as_of - last_live).total_seconds() / 60 if last_live else None
    return {"status": worst, "last_live_at": last_live.strftime("%Y-%m-%dT%H:%M:%SZ") if last_live else None,
            "minutes_since_live": round(mins) if mins is not None else None, "sensors": details}


def run(snap, temporal):
    from .reports import repaired_at
    weights, wsrc = load_weights()
    repairs = repaired_at(snap)
    out = {}
    for dma_id in snap.dmas:
        feed = feed_state(snap, dma_id)
        cutoff = parse_ts(feed["last_live_at"]) if feed["status"] in ("stale", "offline") and feed["last_live_at"] else snap.as_of
        events, p_sig, retired = [], 0.0, 0
        for e in snap.pressure_events:
            if e["dma_id"] != dma_id:
                continue
            start = parse_ts(e["ts_start"])
            if start > cutoff:
                continue  # not yet observable through a stale feed
            end = parse_ts(e["ts_end"]) if e["ts_end"] else None
            rep = repairs.get(dma_id)
            if rep and start < rep and (end is None or end > rep):
                end = rep  # an event that started before a confirmed repair is treated as ended at repair time
                retired += 1
            hours_since_end = 0.0 if end is None or end > snap.as_of else (snap.as_of - end).total_seconds() / 3600
            if hours_since_end > 48:
                continue
            decay = 1.0 if end is None else float(np.exp(-hours_since_end / 24))
            deficit = clamp((NOMINAL_KPA - e["pressure_kpa"]) / 80)
            sig = (0.6 * SEV_W.get(e["severity"], 0.3) + 0.4 * deficit) * decay
            p_sig = max(p_sig, sig)
            events.append({**e, "active": end is None or end > snap.as_of, "signal": round(sig, 3),
                           "hours_since_end": round(hours_since_end, 1)})
        t = temporal.get(dma_id) or {}
        day = t.get("day") or {}
        demand = day.get("demand_surge", 0.0)
        unexplained = p_sig * (1 - demand)  # a drop not explained by demand
        wos = [w for w in snap.work_orders if w["dma_id"] == dma_id and w["status"] != "closed"]
        wo_leak, wo_age, wo_urg, wo_info = 0.0, 0.0, 0.0, []
        for w in wos:
            age_d = (snap.as_of - parse_ts(w["opened_at"])).total_seconds() / 86400
            sla = w["sla_hours_remaining"]
            urg = 1.0 if sla is not None and sla <= 24 else 0.75 if sla is not None and sla <= 48 else 0.5 if sla is not None and sla <= 72 else 0.25
            wo_urg = max(wo_urg, urg)
            wo_age = max(wo_age, clamp(age_d / 14))
            if w["type"] == "suspected_leak":
                wo_leak = max(wo_leak, {"high": 1.0, "medium": 0.7, "low": 0.4}.get(w["priority_hint"], 0.5))
            wo_info.append({"wo_id": w["wo_id"], "type": w["type"], "status": w["status"], "age_days": round(age_d, 1),
                            "sla_hours_remaining": sla, "priority_hint": w["priority_hint"],
                            "assignee_role": w["assignee_role"]})
        z = (weights["bias"] + weights["pressure"] * p_sig + weights["unexplained"] * unexplained
             + weights["wo_leak"] * wo_leak + weights["wo_age"] * wo_age)
        score = float(1 / (1 + np.exp(-z)))
        if p_sig == 0 and wo_leak == 0:
            score = min(score, 0.15)

        conf, caveats, frozen_at = 0.85, [], None
        if feed["status"] == "stale":
            conf, frozen_at = 0.35, feed["last_live_at"]
            caveats.append(f"pressure feed STALE: last live {feed['last_live_at']} ({fmt_age(feed['minutes_since_live'])} ago); pressure inputs frozen")
        elif feed["status"] == "offline":
            conf, frozen_at = 0.2, feed["last_live_at"]
            caveats.append(f"pressure feed OFFLINE since {feed['last_live_at']} ({fmt_age(feed['minutes_since_live'])}); pressure inputs frozen")
        elif feed["status"] == "no_sensor":
            conf = 0.45
            caveats.append("no pressure telemetry for this DMA; hydraulic view relies on work orders only")

        ev = []
        for e in events:
            ev.append(f"{e['event_id']}: {e['severity']} pressure event {e['pressure_kpa']:.0f} kPa since {e['ts_start'][11:16]}Z"
                      + (" (ongoing)" if e["active"] else f" (ended {e['hours_since_end']:.0f} h ago)"))
        if p_sig > 0 and demand >= 0.5:
            ev.append("pressure drop coincides with a demand surge, so it is partly explained by demand")
        elif p_sig > 0:
            ev.append("pressure drop with flat demand, which is consistent with a leak or burst")
        if retired:
            ev.append(f"{retired} pressure event(s) closed out by the confirmed repair at {repairs[dma_id].strftime('%H:%MZ')}")
        for w in wo_info:
            ev.append(f"{w['wo_id']} {w['type']} {w['status']} for {w['age_days']:.0f} d, SLA {w['sla_hours_remaining']} h left")
        out[dma_id] = {"role": "hydraulic", "available": True, "score": round(score, 3), "confidence": conf,
                       "pressure_signal": round(p_sig, 3), "unexplained_by_demand": round(unexplained, 3),
                       "wo_urgency": round(wo_urg, 2), "wo_leak_support": wo_leak, "wo_age_factor": round(wo_age, 2),
                       "feed": feed, "frozen_at": frozen_at, "events": events, "work_orders": wo_info,
                       "evidence": ev, "caveats": caveats, "weights_source": wsrc, "retired_pre_repair": retired}
    return out
