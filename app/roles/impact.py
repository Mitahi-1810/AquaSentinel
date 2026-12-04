"""ROLE 4: Impact ranker.

  (a) loss-likelihood model: LightGBM trained on simulated labelled episodes (app/train.py) that pass through
      the *same* temporal code path, so feature semantics match production. It outputs P(physical loss) from
      temporal, hydraulic and report features together;
  (b) NRW band (kL/day): unbilled-water delta vs baseline, cross-checked against night-flow excess × 24
      (minimum-night-flow method); a billing artifact invalidates the balance channel;
  (c) consequence: critical sites (hospital / clinic / school) within 400 m of the incident location, population,
      and SLA pressure from open work orders.
If the model is unavailable (missing or fault-injected) the role reports model_available=False and fusion
switches to the documented fallback ranker.
"""
import json

import numpy as np

from ..config import CRITICAL_SITE_RADIUS_M, MODEL_DIR
from ..db import Faults
from ..util import clamp, haversine_m

FEATURES = ["nf_z", "nf_uplift_pct", "loss_z", "cons_z", "inflow_z", "billing_artifact", "demand_surge",
            "cusum_stat", "trend_pct", "pressure_signal", "unexplained_by_demand", "wo_leak_support",
            "wo_age_factor", "effective_reports", "n_unique_reports", "social_share", "amplified"]
# Data-quality flags are deliberately NOT model features: staleness is handled by the fusion policy (confidence caps),
# so the model cannot learn shortcuts such as "stale feed means leak".
SITE_W = {"hospital": 1.0, "clinic": 0.8, "school": 0.6, "other": 0.4}
_model = None
_model_meta = None
_active_dir = None  # set by modelops when a challenger is promoted; None means the shipped model in MODEL_DIR


def set_active_dir(d):
    global _model, _model_meta, _active_dir
    _active_dir, _model, _model_meta = d, None, None


def load_model():
    global _model, _model_meta
    if _model is None:
        import lightgbm as lgb
        base = _active_dir or MODEL_DIR
        path = base / "loss_model.txt"
        if not path.exists():
            raise FileNotFoundError("loss model not trained (run: python -m app.train)")
        _model = lgb.Booster(model_file=str(path))
        with open(base / "loss_model_meta.json") as f:
            _model_meta = json.load(f)
    return _model, _model_meta


def model_meta():
    try:
        return load_model()[1]
    except Exception:
        return None


def feature_vector(t, h, r):
    day = (t or {}).get("day") or {}
    flags = set(((t or {}).get("latest") or {}).get("flags", []))
    return {
        "nf_z": day.get("nf_z", 0.0), "nf_uplift_pct": day.get("nf_uplift_pct", 0.0), "loss_z": day.get("loss_z", 0.0),
        "cons_z": day.get("cons_z", 0.0), "inflow_z": day.get("inflow_z", 0.0),
        "billing_artifact": day.get("billing_artifact", 0.0), "demand_surge": day.get("demand_surge", 0.0),
        "cusum_stat": ((t or {}).get("cusum") or {}).get("stat", 0.0), "trend_pct": (t or {}).get("trend_pct_per_day", 0.0),
        "pressure_signal": (h or {}).get("pressure_signal", 0.0), "unexplained_by_demand": (h or {}).get("unexplained_by_demand", 0.0),
        "wo_leak_support": (h or {}).get("wo_leak_support", 0.0), "wo_age_factor": (h or {}).get("wo_age_factor", 0.0),
        "effective_reports": (r or {}).get("effective_reports", 0.0), "n_unique_reports": (r or {}).get("n_unique", 0),
        "social_share": (r or {}).get("social_share", 0.0), "amplified": float(bool((r or {}).get("amplified"))),
    }


def _ood(fv):
    try:
        from ..modelops import ood
        return ood(fv)
    except Exception:
        return []


def predict_loss(fv):
    if Faults.model_down:
        raise RuntimeError("model service unavailable (fault injected)")
    model, meta = load_model()
    x = np.array([[fv[f] for f in FEATURES]], dtype=float)
    p = float(model.predict(x)[0])
    contrib = model.predict(x, pred_contrib=True)[0]
    top = sorted(zip(FEATURES, contrib[:-1]), key=lambda kv: -abs(kv[1]))[:4]
    return p, [{"feature": k, "contribution": round(float(v), 3)} for k, v in top]


def nrw_band(t):
    if not t or not t.get("available"):
        return None
    day, b, latest = t["day"], t["baseline"], t["latest"]
    nf_excess = max(0.0, (latest["nf"] - b["nf_median"]) * 24)
    balance = max(0.0, day["loss_delta_kl"]) if day["billing_artifact"] < 0.5 else None
    cands = [0.7 * nf_excess] + ([balance] if balance is not None else [])
    lo, hi = min(cands), max(cands)
    if hi < 3:
        return {"low": 0.0, "high": round(hi, 0), "method": "no material excess", "nf_excess_24h": round(nf_excess, 1)}
    return {"low": round(lo, 0), "high": round(hi, 0), "nf_excess_24h": round(nf_excess, 1),
            "method": "balance delta vs 0.7 × night-flow excess × 24 h" if balance is not None
            else "night-flow excess only (balance channel distorted by billing artifact)"}


def run(snap, temporal, hydraulic, reports_out):
    out, model_ok, model_err = {}, True, None
    ann = snap.extras.get("reports_annotated", [])
    for dma_id, d in snap.dmas.items():
        t, h, r = temporal.get(dma_id), hydraulic.get(dma_id), reports_out.get(dma_id)
        fv = feature_vector(t, h, r)
        p, contrib = None, []
        try:
            p, contrib = predict_loss(fv)
        except Exception as e:
            model_ok, model_err = False, str(e)
        band = nrw_band(t)
        # incident location: centroid of geolocated recent reports, else DMA centroid
        pts = [(a["lat"], a["lon"]) for a in ann if a["dma_id"] == dma_id and a.get("lat") is not None
               and a["report_id"] in (r or {}).get("report_ids", [])]
        loc = (float(np.mean([p_[0] for p_ in pts])), float(np.mean([p_[1] for p_ in pts]))) if pts else (d["centroid_lat"], d["centroid_lon"])
        sites, crit = [], 0.0
        for s in snap.sites:
            dist = haversine_m(loc[0], loc[1], s["lat"], s["lon"])
            if dist <= CRITICAL_SITE_RADIUS_M or s["dma_id"] == dma_id:
                w = SITE_W.get(s["site_type"], 0.4) * (1.0 if dist <= CRITICAL_SITE_RADIUS_M else 0.4)
                crit = max(crit, w)
                sites.append({"site_id": s["site_id"], "name": s["name"], "site_type": s["site_type"],
                              "distance_m": round(dist), "within_radius": dist <= CRITICAL_SITE_RADIUS_M})
        sites.sort(key=lambda s: s["distance_m"])
        pop = clamp((d.get("population_est") or 30000) / 60000)
        sla = (h or {}).get("wo_urgency", 0.0)
        band_mid = ((band["low"] + band["high"]) / 2) if band else 0.0
        nrw_norm = clamp(band_mid / 80)
        impact = clamp(0.45 * nrw_norm + 0.25 * crit + 0.15 * pop + 0.15 * sla)
        out[dma_id] = {"role": "impact", "available": True, "model_available": p is not None,
                       "loss_probability": round(p, 3) if p is not None else None, "model_top_factors": contrib,
                       "features": fv, "ood_features": _ood(fv) if p is not None else [], "nrw_band_kl_day": band, "critical_sites": sites, "critical_factor": round(crit, 2),
                       "population_factor": round(pop, 2), "sla_factor": round(sla, 2), "impact_score": round(impact, 3),
                       "incident_location": {"lat": round(loc[0], 5), "lon": round(loc[1], 5), "from_reports": bool(pts)}}
    return out, model_ok, model_err
