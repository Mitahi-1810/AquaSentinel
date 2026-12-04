"""ROLE 1: Temporal / NRW anomaly.

Per DMA, against that DMA's own baseline (never absolute levels):
  * robust 28-day baseline (median / MAD) with a 3-day guard band, so a slow-onset leak cannot contaminate its own baseline;
    rows flagged billing_batch or stale are excluded from the baseline;
  * night-flow uplift % and robust z, apparent-loss (inflow - metered) delta and z, consumption and inflow z;
  * CUSUM on standardised night flow over the last 7 days (onset detection, k=0.5, h=4);
  * Theil-Sen night-flow trend;
  * Isolation Forest on the multivariate daily vector [night flow, apparent loss, consumption, inflow];
  * pattern attribution: physical_loss vs billing_artifact vs demand_surge (they can co-occur: scenario D).
`analyze_series` is a pure function; the training-data simulator calls the same code path.
"""
import statistics
from datetime import timedelta

import numpy as np
from scipy.stats import theilslopes
from sklearn.ensemble import IsolationForest

from ..config import METRICS_STALE_HOURS
from ..util import clamp, parse_ts

BASELINE_DAYS = 28
GUARD_DAYS = 3
CUSUM_K, CUSUM_H = 0.5, 4.0
EXCLUDE_FROM_BASELINE = {"billing_batch", "stale"}


def _sig(x):
    return 1 / (1 + np.exp(-x))


def robust(vals, floor_abs=0.0, floor_rel=0.02):
    med = statistics.median(vals)
    mad = statistics.median([abs(v - med) for v in vals]) * 1.4826 if len(vals) > 1 else 0.0
    return med, max(mad, abs(med) * floor_rel, floor_abs)


def build_baseline(history):
    usable = [r for r in history if not (set(r["flags"]) & EXCLUDE_FROM_BASELINE)]
    window = usable[:-GUARD_DAYS] if len(usable) > GUARD_DAYS + 7 else usable
    window = window[-BASELINE_DAYS:]
    if len(window) < 3:
        return None
    nf = robust([r["nf"] for r in window], floor_abs=0.2)
    cons = robust([r["cons"] for r in window], floor_abs=2.0, floor_rel=0.015)
    inflow = robust([r["inflow"] for r in window], floor_abs=2.0, floor_rel=0.015)
    losses = [r["inflow"] - r["cons"] for r in window]
    loss_med = statistics.median(losses)
    loss_mad = statistics.median([abs(v - loss_med) for v in losses]) * 1.4826
    loss = (loss_med, max(loss_mad, abs(loss_med) * 0.15, 3.0))
    return {"n_days": len(window), "start": window[0]["ts"], "end": window[-1]["ts"], "nf": nf, "cons": cons,
            "inflow": inflow, "loss": loss, "rows": window, "n_generated": sum(1 for r in window if r.get("generated"))}


def classify_day(r, b):
    nf_z = (r["nf"] - b["nf"][0]) / b["nf"][1]
    cons_z = (r["cons"] - b["cons"][0]) / b["cons"][1]
    in_z = (r["inflow"] - b["inflow"][0]) / b["inflow"][1]
    loss = r["inflow"] - r["cons"]
    loss_delta = loss - b["loss"][0]
    loss_z = loss_delta / b["loss"][1]
    cons_d, in_d = r["cons"] - b["cons"][0], r["inflow"] - b["inflow"][0]
    billing_flag = "billing_batch" in r["flags"]
    billing = 0.97 if billing_flag else float(_sig(1.5 * (cons_z - 3)) * _sig(2 * (1.5 - in_z)) * (1.0 if loss_delta < 0 else 0.2))
    # demand surge: consumption up AND inflow up by a comparable amount (the extra water is being billed)
    demand = float(_sig(1.5 * (cons_z - 2.5)) * _sig(1.2 * (in_z - 2.0)) * clamp(in_d / cons_d if cons_d > 0 else 0, 0, 1)) if not billing_flag else 0.0
    # physical loss: night flow up and/or unexplained (unbilled) water; the loss channel is ignored when billing distorted it
    loss_term = 0.0 if billing > 0.5 else loss_z * 0.8
    phys = float(_sig(0.9 * (max(nf_z, loss_term) - 3.0)))
    if nf_z > 2 and loss_term > 2:
        phys = min(1.0, phys + 0.15)  # two independent channels agree
    return {"ts": r["ts"], "nf_z": round(nf_z, 2), "cons_z": round(cons_z, 2), "inflow_z": round(in_z, 2),
            "loss_kl": round(loss, 1), "loss_delta_kl": round(loss_delta, 1), "loss_z": round(loss_z, 2),
            "nf_uplift_pct": round((r["nf"] - b["nf"][0]) / b["nf"][0] * 100, 1),
            "cons_pct": round(cons_d / b["cons"][0] * 100, 1), "inflow_pct": round(in_d / b["inflow"][0] * 100, 1),
            "physical_loss": round(phys, 3), "billing_artifact": round(billing, 3), "demand_surge": round(demand, 3)}


def cusum(series, b, days=7):
    s, path, onset, alarm_days = 0.0, [], None, 0
    for r in series[-days:]:
        z = (r["nf"] - b["nf"][0]) / b["nf"][1]
        prev = s
        s = max(0.0, s + z - CUSUM_K)
        if prev == 0 and s > 0:
            onset = r["ts"]
        if s > CUSUM_H:
            alarm_days += 1
        path.append(round(s, 2))
    return {"stat": round(s, 2), "path": path, "alarm": s > CUSUM_H, "alarm_days": alarm_days,
            "onset": onset if s > 0 else None}


_IF_CACHE = {}


def iforest_score(b, r):
    rows = b["rows"]
    if len(rows) < 10:
        return None
    med = np.array([b["nf"][0], max(abs(b["loss"][0]), 1.0), b["cons"][0], b["inflow"][0]])
    X = np.array([[x["nf"], x["inflow"] - x["cons"], x["cons"], x["inflow"]] for x in rows]) / med
    x = np.array([[r["nf"], r["inflow"] - r["cons"], r["cons"], r["inflow"]]]) / med
    key = X.round(6).tobytes()  # the forest only depends on the baseline window, so cache it per window
    if key not in _IF_CACHE:
        model = IsolationForest(n_estimators=60, random_state=7, contamination="auto").fit(X)
        _IF_CACHE[key] = (model, -model.score_samples(X))
        if len(_IF_CACHE) > 256:
            _IF_CACHE.pop(next(iter(_IF_CACHE)))
    model, base = _IF_CACHE[key]
    s = -model.score_samples(x)[0]
    pct = float((base < s).mean())  # share of baseline days that are less anomalous than today
    return {"score": round(float(s), 3), "percentile": round(pct, 3), "anomalous": bool(s > base.max())}


def analyze_series(series, as_of=None, overlays=None, with_iforest=True):
    """series: [{ts, cons, nf, inflow, flags, generated, observed_ts}] daily, ascending."""
    if not series:
        return None
    latest = dict(series[-1])
    history = series[:-1]
    b = build_baseline(history)
    applied_overlays = []
    for o in overlays or []:
        if o["ts"] >= latest.get("observed_ts", latest["ts"]):
            latest["flags"] = sorted(set([f for f in latest["flags"] if f != "ok"] + o["flags"]))
            applied_overlays.append(o)
    if b is None:
        return {"role": "temporal", "available": False, "reason": "insufficient history (<3 baseline days)",
                "score": 0.0, "confidence": 0.2, "patterns": [], "latest": latest}
    day = classify_day(latest, b)
    timeline = [classify_day(r, b) for r in series[-8:-1]] + [day]
    cs = cusum(series, b)
    try:
        nf_last = [r["nf"] for r in series[-7:]]
        slope = theilslopes(nf_last)[0] if len(nf_last) >= 3 else 0.0
    except Exception:
        slope = 0.0
    trend_pct_day = round(slope / b["nf"][0] * 100, 2)
    ifo = iforest_score(b, latest) if with_iforest else None

    phys = day["physical_loss"]
    if cs["alarm"]:
        phys = clamp(phys + 0.1 * min(cs["alarm_days"], 3) / 3)
    if ifo and ifo["anomalous"] and day["billing_artifact"] < 0.5:
        phys = clamp(phys + 0.05)

    # Data freshness / quality
    flags = set(latest["flags"])
    conf, caveats = 0.9, []
    obs_ts = latest.get("observed_ts") or latest["ts"]
    age_h = None
    if as_of is not None:
        age_h = (as_of - parse_ts(latest["ts"])).total_seconds() / 3600
        if age_h > METRICS_STALE_HOURS:
            conf *= 0.5
            caveats.append(f"newest metric row is {age_h:.0f} h old (>{METRICS_STALE_HOURS} h)")
    if "stale" in flags:
        conf *= 0.5
        caveats.append(f"metrics flagged stale; using last known readings observed {obs_ts}")
    if "estimated" in flags:
        conf *= 0.8
        caveats.append("readings are estimated, not measured")
    if "interpolated" in flags:
        conf *= 0.85
        caveats.append("readings are interpolated")
    gen_share = b["n_generated"] / b["n_days"]
    if gen_share > 0.5:
        conf *= 0.9
        caveats.append(f"baseline is {gen_share:.0%} generated history (see data note)")

    patterns = []
    if phys >= 0.35:
        ev = []
        if day["nf_z"] > 1.5:
            ev.append(f"night flow {latest['nf']:.1f} kL/h = {day['nf_uplift_pct']:+.0f}% vs {b['n_days']}d baseline {b['nf'][0]:.1f} (z={day['nf_z']:.1f})")
        if day["loss_z"] > 1.5 and day["billing_artifact"] < 0.5:
            ev.append(f"apparent loss {day['loss_kl']:.0f} kL/d vs baseline {b['loss'][0]:.0f} (+{day['loss_delta_kl']:.0f} kL/d unbilled)")
        if cs["alarm"]:
            ev.append(f"CUSUM alarm for {cs['alarm_days']} day(s), drift onset {cs['onset'][:10] if cs['onset'] else 'n/a'}")
        if trend_pct_day > 1:
            ev.append(f"night-flow trend {trend_pct_day:+.1f}%/day over 7 days (Theil-Sen)")
        if ifo and ifo["anomalous"]:
            ev.append("Isolation Forest: today is more anomalous than every baseline day")
        patterns.append({"type": "night_flow_uplift" if day["nf_z"] > 2 else "apparent_loss_widening",
                         "label": "Suspected physical loss", "score": round(phys, 3), "evidence": ev})
    if day["billing_artifact"] >= 0.5:
        patterns.append({"type": "billing_artifact", "label": "Likely billing/metering artifact",
                         "score": day["billing_artifact"],
                         "evidence": [f"metered consumption {day['cons_pct']:+.0f}% while inflow {day['inflow_pct']:+.1f}%",
                                      f"apparent loss went negative ({day['loss_kl']:.0f} kL/d): artifact signature, not a leak"]
                         + (["row carries data_quality_flags=billing_batch"] if "billing_batch" in flags else [])})
    if day["demand_surge"] >= 0.5:
        patterns.append({"type": "demand_surge", "label": "Demand surge (e.g. heat)", "score": day["demand_surge"],
                         "evidence": [f"consumption {day['cons_pct']:+.0f}% and inflow {day['inflow_pct']:+.0f}% rose together",
                                      f"night flow z={day['nf_z']:.1f}" + (" (flat)" if day["nf_z"] < 2 else " (also elevated, so a separate cause)")]})
    recent = [t for t in timeline[:-1] if t["billing_artifact"] >= 0.5 or t["demand_surge"] >= 0.5 or t["physical_loss"] >= 0.5]
    return {
        "role": "temporal", "available": True, "score": round(phys, 3), "confidence": round(conf, 3),
        "patterns": patterns, "day": day, "timeline": timeline, "cusum": cs, "trend_pct_per_day": trend_pct_day,
        "iforest": ifo, "caveats": caveats, "applied_overlays": applied_overlays,
        "latest": {"ts": latest["ts"], "observed_ts": obs_ts, "nf": latest["nf"], "cons": latest["cons"],
                   "inflow": latest["inflow"], "flags": sorted(flags), "source": latest.get("source"), "age_h": age_h},
        "baseline": {"n_days": b["n_days"], "start": b["start"], "end": b["end"], "nf_median": round(b["nf"][0], 2),
                     "loss_median": round(b["loss"][0], 1), "cons_median": round(b["cons"][0], 1),
                     "inflow_median": round(b["inflow"][0], 1), "generated_share": round(gen_share, 2)},
        "recent_events": [{"ts": t["ts"], "billing_artifact": t["billing_artifact"], "demand_surge": t["demand_surge"],
                           "physical_loss": t["physical_loss"]} for t in recent],
    }


def run(snap):
    out = {}
    for dma_id in snap.dmas:
        rows = snap.metrics.get(dma_id, [])
        series = [{"ts": r["ts"], "cons": r["metered_consumption_kl"], "nf": r["night_flow_kl_h"],
                   "inflow": r["inflow_kl"] if r["inflow_kl"] is not None else r["metered_consumption_kl"],
                   "flags": r["data_quality_flags"], "generated": r["generated"], "observed_ts": r["observed_ts"],
                   "source": r["source"]} for r in rows]
        res = analyze_series(series, snap.as_of, snap.flag_overlays.get(dma_id))
        if res:
            res["series"] = [{"ts": r["ts"], "nf": r["nf"], "loss": round(r["inflow"] - r["cons"], 1), "cons": r["cons"],
                              "inflow": r["inflow"], "generated": r["generated"], "flags": r["flags"]} for r in series[-21:]]
        out[dma_id] = res
    return out
