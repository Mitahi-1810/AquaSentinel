"""FUSION POLICY LAYER (versioned: config.POLICY_VERSION).

Combines the four role outputs per DMA into one ranked, explained, confidence-scored recommendation.
The policy is explicit, versioned and deterministic so the operator and the judges can audit it:

 1. Role availability: a missing role is a *gap*. The remaining roles are fused, the gap is surfaced, and confidence is cut.
    If the loss model is unavailable, the documented FALLBACK ranker (fixed weights) is used and review_required is forced.
 2. Hypothesis attribution: physical loss / billing-metering artifact / demand surge / report-driven unverified /
    stale-data. More than one can hold at once (multi-cause, scenario D).
 3. Conflict rules (examples):
      - reports spike while SCADA is flat: VERIFICATION-FIRST, hydraulic confidence lowered, review_required;
      - billing artifact: the balance channel is ignored, desk review instead of a crew;
      - pressure drop during a demand surge: partly explained by demand;
      - stale/offline feed: rank FROZEN at last_live_at, confidence capped (no false high certainty).
 4. Priority score = weighted, visible factors (0–100). Confidence = role confidences × agreement × caps.
 5. Next step is always a *safe* action (verify before excavating; never valves, billing changes or theft verdicts).
"""
from .config import FALLBACK_VERSION, POLICY_VERSION
from .util import clamp, fmt_age

WEIGHTS = {"loss_likelihood": 0.40, "impact": 0.25, "citizen_signal": 0.15, "hydraulic_stress": 0.10, "urgency": 0.10}
FALLBACK_WEIGHTS = {"temporal": 0.55, "hydraulic": 0.25, "reports": 0.20}
ROLE_CONF_W = {"temporal": 0.4, "hydraulic": 0.25, "reports": 0.2, "impact": 0.15}

ACTIONS = {
    "acoustic_verify": {"label": "Acoustic crew: verify before excavation", "crew_type": "acoustic_survey",
                        "bn": "শব্দ শনাক্তকারী যন্ত্র দিয়ে পাইপে লিক আছে কি না যাচাই করতে মাঠে দল পাঠানো"},
    "field_verify": {"label": "Verification-first: call back reporters + field pressure check at landmark (no excavation)",
                     "crew_type": "pressure_survey", "bn": "অভিযোগকারীদের সাথে যোগাযোগ করে এবং ঘটনাস্থলে পানির চাপ মেপে যাচাই করা (খনন নয়)"},
    "sensor_check": {"label": "Restore/verify pressure feed + manual pressure reading; do not act on stale data alone",
                     "crew_type": "pressure_survey", "bn": "সেন্সরের তথ্য প্রবাহ ঠিক করা ও হাতে চাপ মেপে যাচাই করা; পুরনো তথ্যের ভিত্তিতে সিদ্ধান্ত নয়"},
    "billing_review": {"label": "NRW analyst desk review of billing batch / meter reads (no field dispatch)",
                       "crew_type": None, "bn": "বিলিং ব্যাচ ও মিটার রিডিং ডেস্কে পর্যালোচনা (মাঠে দল পাঠানো নয়)"},
    "dma_review": {"label": "DMA review: demand-driven change; monitor pressure, no leak action yet",
                   "crew_type": None, "bn": "ডিএমএ পর্যালোচনা: চাহিদাজনিত পরিবর্তন; চাপ পর্যবেক্ষণ"},
    "monitor": {"label": "Monitor; no action needed now", "crew_type": None, "bn": "পর্যবেক্ষণ চালিয়ে যাওয়া"},
}


def band(c):
    return "high" if c >= 0.75 else "medium" if c >= 0.5 else "low"


def fuse_one(dma, t, h, r, i, frozen_prev=None):
    gaps = [name for name, out in (("temporal", t), ("hydraulic", h), ("reports", r), ("impact", i)) if out is None]
    day = (t or {}).get("day") or {}
    T = (t or {}).get("score", 0.0) if t else None
    H = (h or {}).get("score", 0.0) if h else None
    R = (r or {}).get("score", 0.0) if r else None
    amplified = bool((r or {}).get("amplified"))
    model_used = bool(i and i.get("model_available") and t is not None)
    if model_used:
        L, ranker = i["loss_probability"], (i.get("model_version") or "lightgbm")
    else:
        parts = {"temporal": T, "hydraulic": H, "reports": (R or 0) * (0.5 if amplified else 1) if R is not None else None}
        avail = {k: v for k, v in parts.items() if v is not None}
        wsum = sum(FALLBACK_WEIGHTS[k] for k in avail) or 1
        L = sum(FALLBACK_WEIGHTS[k] * v for k, v in avail.items()) / wsum
        ranker = FALLBACK_VERSION
    billing = day.get("billing_artifact", 0.0)
    demand = day.get("demand_surge", 0.0)
    feed = (h or {}).get("feed", {}).get("status", "unknown")
    metric_flags = set(((t or {}).get("latest") or {}).get("flags", []))
    stale_metrics = "stale" in metric_flags
    stale_feed = feed in ("stale", "offline")

    hyps, conflicts = [], []
    physical = L >= 0.5 and (T is None or T >= 0.3 or stale_metrics)
    if physical:
        hyps.append("physical_loss")
    if billing >= 0.5:
        hyps.append("billing_artifact")
    if demand >= 0.5:
        hyps.append("demand_surge")
    report_driven = R is not None and R >= 0.35 and (T is None or T < 0.3) and not physical
    if report_driven:
        hyps.append("report_driven_unverified")
        conflicts.append({"type": "reports_vs_scada",
                          "detail": f"citizen signal high (R={R:.2f}, {r['n_unique']} unique of {r['n_reports_24h']} reports) "
                                    f"but DMA metrics flat (night flow {day.get('nf_uplift_pct', 0):+.0f}%, balance Δ {day.get('loss_delta_kl', 0):+.0f} kL)",
                          "resolution": "verification-first; hydraulic/temporal confidence lowered; review_required"})
    if billing >= 0.5:
        conflicts.append({"type": "balance_distorted",
                          "detail": f"apparent loss went negative ({day.get('loss_kl', 0):.0f} kL/d) because metered consumption jumped while inflow is flat",
                          "resolution": "balance channel ignored for leak scoring; desk review of billing batch"})
    if h and h.get("pressure_signal", 0) > 0.2 and demand >= 0.5:
        conflicts.append({"type": "pressure_vs_demand", "detail": "pressure drop coincides with demand surge",
                          "resolution": "pressure evidence partly attributed to demand; leak attribution relies on night flow / balance"})
    if physical and demand >= 0.5:
        conflicts.append({"type": "multi_cause", "detail": "demand surge AND unexplained night flow / unbilled water at the same time",
                          "resolution": "both causes reported; the leak component is ranked on the unbilled-water excess"})
    if stale_feed:
        hyps.append("stale_pressure_feed")
        conflicts.append({"type": "stale_data",
                          "detail": f"pressure feed {feed.upper()} since {h['feed'].get('last_live_at')} ({fmt_age(h['feed'].get('minutes_since_live'))})",
                          "resolution": "rank frozen at last live timestamp; confidence capped; no auto-escalation on stale data"})
    if stale_metrics:
        conflicts.append({"type": "stale_metrics", "detail": f"metric overlay flags {sorted(metric_flags)}; last known readings retained from {(t or {}).get('latest', {}).get('observed_ts')}",
                          "resolution": "confidence capped; values shown with original observation time"})
    for cav in (t or {}).get("caveats", []):
        if "h old" in cav:
            conflicts.append({"type": "metrics_age", "detail": cav, "resolution": "confidence reduced; awaiting next daily metrics"})
    if (r or {}).get("retired_pre_repair") or (h or {}).get("retired_pre_repair"):
        conflicts.append({"type": "post_repair", "detail": "signals from before the confirmed repair were retired",
                          "resolution": "rank refreshed on post-repair observations only"})
    if not hyps:
        hyps.append("no_significant_pattern")

    # ---- priority score with explicit factors
    imp = (i or {}).get("impact_score", 0.0)
    urgency = max((h or {}).get("wo_urgency", 0.0) * (1.0 if physical or report_driven else 0.5), (h or {}).get("wo_age_factor", 0.0) * 0.5)
    citizen = (R or 0.0) * (0.6 if amplified else 1.0)
    hyd = (H or 0.0) * (0.5 if stale_feed else 1.0)
    # report-driven items get a bounded, unverified suspicion (never more than 0.45 × citizen signal)
    suspicion = max(L, 0.45 * (R or 0.0)) if report_driven else L
    values = {"loss_likelihood": suspicion, "impact": imp, "citizen_signal": citizen, "hydraulic_stress": hyd, "urgency": urgency}
    if billing >= 0.5 and not physical:
        values["impact"] = imp * 0.3  # artifact: impact of a non-loss is small
    factors = [{"factor": k, "value": round(v, 3), "weight": WEIGHTS[k], "points": round(100 * WEIGHTS[k] * v, 1)} for k, v in values.items()]
    score = round(sum(f["points"] for f in factors), 1)

    # ---- confidence
    confs = {"temporal": (t or {}).get("confidence"), "hydraulic": (h or {}).get("confidence"),
             "reports": (r or {}).get("confidence"), "impact": 0.85 if model_used else 0.5 if i else None}
    if report_driven and confs["hydraulic"] is not None:
        confs["hydraulic"] *= 0.6  # brief: reports spike + SCADA flat, so lower hydraulic confidence
    avail = {k: v for k, v in confs.items() if v is not None}
    base = sum(ROLE_CONF_W[k] * v for k, v in avail.items()) / (sum(ROLE_CONF_W[k] for k in avail) or 1)
    agree_sig = [s for s in (T is not None and T >= 0.5, H is not None and H >= 0.5, R is not None and R >= 0.35 and not amplified) if s]
    n_dir = sum(1 for x in (T, H, R) if x is not None)
    if physical:
        base *= 0.8 + 0.2 * (len(agree_sig) / max(n_dir, 1))
    hard_conflicts = [c for c in conflicts if c["type"] in ("reports_vs_scada", "stale_data", "stale_metrics", "metrics_age")]
    base *= 0.85 ** len(hard_conflicts)
    base *= 0.85 ** len(gaps)
    caps, conf = [], base
    def cap(v, why):
        nonlocal conf
        if conf > v:
            conf = v
            caps.append(why)
    if feed == "offline":
        cap(0.35, "pressure feed offline (cap 0.35)")
    elif feed == "stale":
        cap(0.5, "pressure feed stale (cap 0.50)")
    if stale_metrics:
        cap(0.45, "metrics flagged stale (cap 0.45)")
    if not model_used:
        cap(0.6, "fallback ranker in use (cap 0.60)")
    if report_driven:
        cap(0.55, "report-driven, unverified by SCADA (cap 0.55)")
    if amplified:
        cap(0.6, "amplified social reports (cap 0.60)")
    conf = round(clamp(conf), 3)

    # ---- frozen rank on stale feeds
    frozen = None
    if stale_feed and frozen_prev is not None:
        frozen = {"at": h["feed"].get("last_live_at"), "frozen_score": frozen_prev["score"], "live_score": score,
                  "snapshot_ts": frozen_prev.get("as_of")}
        score = frozen_prev["score"]

    # ---- safe next step
    if stale_feed and (physical or (H or 0) > 0.4):
        action = "sensor_check"
    elif physical:
        action = "acoustic_verify"
    elif report_driven:
        action = "field_verify"
    elif billing >= 0.5:
        action = "billing_review"
    elif demand >= 0.5:
        action = "dma_review"
    elif stale_feed:
        action = "sensor_check"
    elif score >= 35:
        action = "field_verify"
    else:
        action = "monitor"
    secondary = "acoustic_verify" if action == "sensor_check" and physical else None

    review_required = bool(conf < 0.6 or hard_conflicts or gaps or not model_used or billing >= 0.5 or amplified)
    review_reasons = ([f"confidence {conf:.2f} < 0.60"] if conf < 0.6 else []) + [c["type"] for c in hard_conflicts] \
        + [f"role down: {g}" for g in gaps] + (["fallback ranker"] if not model_used else []) \
        + (["possible data artifact"] if billing >= 0.5 else []) + (["amplified social reports"] if amplified else [])

    alternatives = sorted([
        {"hypothesis": "physical leak / burst", "support": round(L, 2)},
        {"hypothesis": "billing / metering artifact", "support": round(billing, 2)},
        {"hypothesis": "demand surge (heat / usage)", "support": round(demand, 2)},
        {"hypothesis": "customer-side or localized supply issue (reports only)", "support": round((R or 0) * (1 - (T or 0)), 2)},
        {"hypothesis": "sensor / ingest fault", "support": 0.8 if stale_feed or stale_metrics else 0.05},
    ], key=lambda a: -a["support"])
    human = ["Coordinator approves or rejects any crew dispatch (system never auto-dispatches)"]
    if action in ("acoustic_verify", "sensor_check"):
        human.append("Crew lead decides on excavation only after acoustic / pressure verification")
    if report_driven or amplified:
        human.append("NRW analyst confirms whether the report cluster reflects a network problem")
    if billing >= 0.5:
        human.append("NRW analyst validates the billing batch and documents the false positive")
    if stale_feed:
        human.append("Coordinator decides whether to wait for feed recovery or verify manually")
    patterns = []
    for p in (t or {}).get("patterns", []):
        patterns.append({"type": p["type"], "label": p["label"], "score": p["score"], "evidence": p["evidence"], "role": "temporal"})
    if h and h.get("pressure_signal", 0) >= 0.3:
        patterns.append({"type": "pressure_stress", "label": "Hydraulic stress", "score": h["score"], "evidence": h["evidence"], "role": "hydraulic"})
    if r and r.get("n_reports_24h", 0) >= 2:
        patterns.append({"type": "report_cluster" if not amplified else "report_flood", "label": "Citizen report cluster" + (" (amplified)" if amplified else ""),
                         "score": r["score"], "evidence": r["evidence"], "role": "reports"})
    return {
        "dma_id": dma["dma_id"], "dma_name": dma["name"], "zone_code": dma["zone_code"],
        "priority_score": score, "factors": factors, "loss_likelihood": round(L, 3), "ranker": ranker,
        "confidence": conf, "confidence_band": band(conf), "confidence_caps": caps, "review_required": review_required,
        "review_reasons": review_reasons, "hypotheses": hyps, "patterns": patterns, "conflicts": conflicts,
        "role_gaps": gaps, "action": action, "action_label": ACTIONS[action]["label"], "crew_type": ACTIONS[action]["crew_type"],
        "secondary_action": secondary, "alternatives": alternatives, "human_decisions": human, "frozen": frozen,
        "feed_status": feed, "role_scores": {"temporal": T, "hydraulic": H, "reports": R, "model_p_loss": (i or {}).get("loss_probability")},
        "role_confidence": {k: (round(v, 3) if v is not None else None) for k, v in confs.items()},
        "policy_version": POLICY_VERSION,
    }
