"""Detector benchmark against the methods utilities run today (python -m app.benchmark).

Question: on the same daily DMA data, does AquaSentinel find real leaks sooner, with fewer wasted crew trips, than
the rules a DMA programme typically uses?

Detectors, all fed the same daily series, one day at a time (no look-ahead):
  1. mnf_threshold   the common DMA rule: alarm when night flow exceeds the trailing 28-day median by 20%.
  2. cusum           statistical change detection on night flow alone (one-sided CUSUM, k = 0.5, h = 4), no attribution.
  3. temporal_role   AquaSentinel role 1: robust baseline with guard band, night flow plus unbilled-water channel,
                     CUSUM, trend and billing / demand attribution. Alarm when P(physical loss) >= 0.5.
  4. aquasentinel    the shipped LightGBM loss model fed metrics-only features (pressure, work orders and reports are set
                     to neutral so the comparison with 1-3 is fair). Alarm when P >= 0.5.
  5. aquasentinel_confirmed  the same model with the operating rule a control room would use before sending a crew:
                     two consecutive days at P >= 0.5, or one day at P >= 0.9.

Test set: fresh episodes from seed 2026 (the model trained on seed 11). 60 days each. Conditions: normal, leak (slow or
step onset, 4-70% night-flow uplift), billing batch artifact (flag missing 30% of the time), heat demand surge lasting
3-6 days, heat plus leak, and frozen (stale) feed. A day-by-day evaluation runs from day 36 to day 59.

Scoring, modelled on the BattLeDIM 2020 benchmark idea (an economic score with a detection time window):
  * a leak counts as detected if the first alarm comes within 7 days of onset;
  * an alarm before onset, or anywhere in a no-leak episode, is a false alarm (one wasted crew shift, Tk 12,000);
  * the value of a detection is the water not lost: leak rate x (30 days - detection delay) x Tk 25 per kL, where 30 days
    stands for the time a leak would otherwise run until it surfaces or a routine survey finds it (assumption).
Every parameter is printed in the output so the result can be rerun and challenged.
"""
import json
import statistics
import time
from datetime import datetime, timedelta, timezone

import numpy as np

from .config import MODEL_DIR
from .roles.impact import FEATURES, load_model
from .roles.temporal import CUSUM_H, CUSUM_K, analyze_series

SEED, N_EPISODES, DAYS, EVAL_FROM = 2026, 600, 60, 36
WINDOW_DAYS, HORIZON_DAYS, CREW_SHIFT_TK, TK_PER_KL = 7, 30, 12000, 25.0
KINDS = ["normal", "leak", "billing", "heat", "heat_leak", "stale"]
PROBS = [0.25, 0.30, 0.13, 0.12, 0.10, 0.10]
OUT = MODEL_DIR / "benchmark.json"


def episode(rng, kind):
    c0 = rng.uniform(200, 700)
    loss0 = c0 * rng.uniform(0.02, 0.08)
    nf0 = (c0 + loss0) / 24 * rng.uniform(0.35, 0.7)
    noise = rng.uniform(1.0, 2.2)
    leak = kind in ("leak", "heat_leak")
    onset = int(rng.integers(40, 56)) if leak else None
    uplift = float(rng.choice([rng.uniform(0.04, 0.12), rng.uniform(0.12, 0.3), rng.uniform(0.3, 0.7)])) if leak else 0.0
    gradual = rng.random() < 0.5
    event_day = int(rng.integers(40, 57))
    heat_len = int(rng.integers(3, 7))
    t0 = datetime(2025, 9, 1, tzinfo=timezone.utc)
    series, ar, leak_kl_day = [], 0.0, 0.0
    for k in range(DAYS):
        cons = c0 * (1 + 0.012 * noise * rng.standard_t(4))
        loss = loss0 * (1 + 0.06 * noise * rng.standard_t(4))
        ar = 0.6 * ar + 0.025 * noise * rng.standard_t(5)
        nf = nf0 * (1 + ar)
        flags = ["ok"] if rng.random() > 0.04 else ["estimated"]
        if leak and k >= onset:
            frac = min(1.0, (k - onset + 1) / 4) if gradual else 1.0
            extra = nf0 * uplift * frac
            nf += extra
            loss += extra * 24 * 0.85
            leak_kl_day = nf0 * uplift * 24 * 0.85
        if kind in ("heat", "heat_leak") and event_day <= k < event_day + heat_len:
            surge = rng.uniform(0.06, 0.18)
            cons *= 1 + surge
            nf *= 1 + surge * 0.6  # hot nights: more tank refilling, so some night-flow rise is legitimate demand
        if kind == "billing" and k == event_day:
            cons *= 1 + rng.uniform(0.15, 0.5)
            loss -= cons * 0.25
            flags = ["billing_batch"] if rng.random() < 0.7 else ["ok"]
        inflow = cons + loss if not (kind == "billing" and k == event_day) else series[-1]["inflow"] * (1 + rng.normal(0, 0.005))
        series.append({"ts": (t0 + timedelta(days=k)).strftime("%Y-%m-%dT%H:%M:%SZ"), "cons": cons,
                       "nf": min(nf, inflow / 24 * 0.97), "inflow": inflow, "flags": flags, "generated": True})
    if kind == "stale":  # the feed freezes: readings repeat the last live value, flagged stale, sometimes not flagged
        for k in range(event_day, DAYS):
            series[k] = {**series[event_day - 1], "ts": series[k]["ts"], "flags": ["stale"] if rng.random() < 0.7 else ["ok"]}
    return {"kind": kind, "series": series, "onset": onset, "uplift": uplift, "leak_kl_day": leak_kl_day}


def det_mnf(series, d, factor=1.2):
    hist = [r["nf"] for r in series[max(0, d - 28):d]]
    return series[d]["nf"] > factor * statistics.median(hist)


def det_cusum(series, d):
    hist = [r["nf"] for r in series[max(0, d - 28):d - 7]]
    med = statistics.median(hist)
    mad = max(statistics.median([abs(v - med) for v in hist]) * 1.4826, 0.02 * med, 0.2)
    s = 0.0
    for r in series[d - 6:d + 1]:
        s = max(0.0, s + (r["nf"] - med) / mad - CUSUM_K)
    return s > CUSUM_H


def _metrics_fv(t):
    day = t["day"]
    fv = {f: 0.0 for f in FEATURES}
    fv.update({"nf_z": day["nf_z"], "nf_uplift_pct": day["nf_uplift_pct"], "loss_z": day["loss_z"], "cons_z": day["cons_z"],
               "inflow_z": day["inflow_z"], "billing_artifact": day["billing_artifact"], "demand_surge": day["demand_surge"],
               "cusum_stat": t["cusum"]["stat"], "trend_pct": t["trend_pct_per_day"]})
    return fv


def run_benchmark(n=N_EPISODES, seed=SEED, model=None):
    rng = np.random.default_rng(seed)
    meta = {}
    if model is None:
        model, meta = load_model()
    eps = [episode(rng, rng.choice(KINDS, p=PROBS)) for _ in range(n)]
    names = ["mnf_threshold", "cusum", "temporal_role", "aquasentinel", "aquasentinel_confirmed",
             "mnf_threshold_10pct", "mnf_threshold_15pct", "mnf_threshold_30pct"]
    first = {nm: [] for nm in names}
    for ep in eps:
        s = ep["series"]
        alarm = {nm: None for nm in names}
        prev_p = 0.0
        for d in range(EVAL_FROM, DAYS):
            todo = [nm for nm in names if alarm[nm] is None or (ep["onset"] is not None and isinstance(alarm[nm], int) and alarm[nm] < ep["onset"])]
            if not todo:
                break
            t = analyze_series(s[:d + 1], with_iforest=False)
            p = float(model.predict(np.array([[_metrics_fv(t)[f] for f in FEATURES]]))[0])
            fired = {"mnf_threshold": det_mnf(s, d), "mnf_threshold_10pct": det_mnf(s, d, 1.1),
                     "mnf_threshold_15pct": det_mnf(s, d, 1.15), "mnf_threshold_30pct": det_mnf(s, d, 1.3), "cusum": det_cusum(s, d), "temporal_role": t["score"] >= 0.5,
                     "aquasentinel": p >= 0.5,
                     "aquasentinel_confirmed": (p >= 0.5 and prev_p >= 0.5) or p >= 0.9}
            prev_p = p
            for nm in todo:
                if fired[nm]:
                    if alarm[nm] is None:
                        alarm[nm] = d
                    elif ep["onset"] is not None and alarm[nm] < ep["onset"] <= d:
                        alarm[nm] = ("fa_then", alarm[nm], d)  # false alarm first, then a real detection
        for nm in names:
            first[nm].append(alarm[nm])

    def summarise(nm):
        det, delays, fa_eps, value_kl, size = 0, [], 0, 0.0, {"small (4-12%)": [0, 0], "medium (12-30%)": [0, 0], "large (30-70%)": [0, 0]}
        n_leak = sum(1 for e in eps if e["onset"] is not None)
        fa_by_kind = {}
        for ep, a in zip(eps, first[nm]):
            fa = False
            hit_day = None
            if isinstance(a, tuple):
                fa, hit_day = True, a[2]
            elif a is not None:
                if ep["onset"] is None or a < ep["onset"]:
                    fa = True
                else:
                    hit_day = a
            if fa:
                fa_eps += 1
                fa_by_kind[str(ep["kind"])] = fa_by_kind.get(str(ep["kind"]), 0) + 1
            if ep["onset"] is not None:
                key = "small (4-12%)" if ep["uplift"] < 0.12 else "medium (12-30%)" if ep["uplift"] < 0.3 else "large (30-70%)"
                size[key][1] += 1
                if hit_day is not None and hit_day - ep["onset"] <= WINDOW_DAYS:
                    det += 1
                    size[key][0] += 1
                    delay = hit_day - ep["onset"]
                    delays.append(delay)
                    value_kl += ep["leak_kl_day"] * (HORIZON_DAYS - delay)
        value_tk = value_kl * TK_PER_KL
        cost_tk = fa_eps * CREW_SHIFT_TK
        return {"detected": det, "leaks": n_leak, "recall": round(det / n_leak, 3),
                "median_delay_days": statistics.median(delays) if delays else None,
                "mean_delay_days": round(statistics.mean(delays), 2) if delays else None,
                "false_alarm_episodes": fa_eps, "false_alarm_rate": round(fa_eps / len(eps), 3),
                "false_alarms_by_condition": fa_by_kind,
                "recall_by_size": {k: (round(v[0] / v[1], 3) if v[1] else None) for k, v in size.items()},
                "water_saved_kl": round(value_kl), "value_tk": round(value_tk), "false_alarm_cost_tk": cost_tk,
                "net_economic_score_tk": round(value_tk - cost_tk)}

    res = {nm: summarise(nm) for nm in names}
    kinds = {str(k): sum(1 for e in eps if e["kind"] == k) for k in KINDS}
    return {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "seed": seed, "episodes": n,
            "episodes_by_condition": kinds, "model_version": meta.get("model_version"),
            "parameters": {"days": DAYS, "eval_from_day": EVAL_FROM, "detection_window_days": WINDOW_DAYS,
                           "horizon_days": HORIZON_DAYS, "crew_shift_tk": CREW_SHIFT_TK, "tk_per_kl": TK_PER_KL,
                           "mnf_rule": "night flow > 1.2 x trailing 28-day median",
                           "cusum": f"k={CUSUM_K}, h={CUSUM_H}, 7-day window, baseline excludes last 7 days",
                           "aquasentinel_features": "metrics only; pressure, work orders and reports neutral"},
            "results": res}


ROBUSTNESS_SEEDS = (101, 202, 303, 404)


def main():
    t0 = time.time()
    res = run_benchmark()
    res["robustness"] = {}
    for sd in ROBUSTNESS_SEEDS:
        r = run_benchmark(seed=sd)["results"]
        res["robustness"][str(sd)] = {k: {"recall": v["recall"], "false_alarm_rate": v["false_alarm_rate"],
                                          "net_economic_score_tk": v["net_economic_score_tk"]} for k, v in r.items()}
    OUT.write_text(json.dumps(res, indent=2))
    print(f"{res['episodes']} episodes {res['episodes_by_condition']}  ({time.time() - t0:.0f}s)")
    print(f"{'detector':<15}{'recall':>8}{'median delay':>14}{'false alarms':>14}{'net score Tk':>16}  recall by size")
    for nm, r in res["results"].items():
        print(f"{nm:<15}{r['recall']:>8.3f}{str(r['median_delay_days']):>14}{r['false_alarm_rate']:>14.3f}"
              f"{r['net_economic_score_tk']:>16,}  {r['recall_by_size']}  FA by condition {r['false_alarms_by_condition']}")
    print(f"written {OUT}")


if __name__ == "__main__":
    main()
