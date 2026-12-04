"""Offline training for the learned parts (run: python -m app.train).

Episode simulator: each episode is a synthetic DMA with 35 normal days plus an injected condition, mirroring
the signatures documented in Data_Pack/README.md:
  normal · leak (gradual or step onset, 6–70% night-flow uplift, unbilled water up) · billing_batch artifact ·
  heat demand surge · heat + leak (scenario D) · report flood without leak (scenario B) · stale feed with leak.
Hydraulic and report observations are sampled conditionally on the true state (leaks produce pressure events
55% of the time; floods produce many amplified social posts with no physical change).
Daily features are computed by the production temporal role (analyze_series), so train and serve match.

Outputs: app/models/loss_model.txt (LightGBM), loss_model_meta.json (CV metrics, feature importances),
         hydraulic_weights.json (logistic regression weights for the hydraulic role).
"""
import json
import time
from datetime import datetime, timedelta, timezone

import lightgbm as lgb
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import StratifiedKFold

from .config import MODEL_DIR
from .roles.impact import FEATURES
from .roles.temporal import analyze_series

KINDS = ["normal", "leak", "billing", "heat", "heat_leak", "flood", "stale_leak", "stale_normal", "small_leak"]
PROBS = [0.27, 0.18, 0.10, 0.10, 0.06, 0.10, 0.05, 0.05, 0.09]


def simulate_episode(rng, kind):
    c0 = rng.uniform(200, 700)
    loss0 = c0 * rng.uniform(0.02, 0.08)
    nf0 = (c0 + loss0) / 24 * rng.uniform(0.35, 0.7)
    t0 = datetime(2025, 10, 1, tzinfo=timezone.utc)
    days, series, ar = 36, [], 0.0
    noise = rng.uniform(1.0, 2.2)  # per-DMA meter noise level
    onset = days - int(rng.integers(1, 5))
    uplift = rng.uniform(0.04, 0.12) if kind == "small_leak" else rng.uniform(0.10, 0.7)
    gradual = rng.random() < 0.5
    for k in range(days):
        cons = c0 * (1 + 0.012 * noise * rng.standard_t(4))
        loss = loss0 * (1 + 0.06 * noise * rng.standard_t(4))
        ar = 0.6 * ar + 0.025 * noise * rng.standard_t(5)
        nf = nf0 * (1 + ar)
        flags = ["ok"] if rng.random() > 0.04 else ["estimated"]
        leak_now = kind in ("leak", "heat_leak", "stale_leak", "small_leak") and k >= onset
        if leak_now:
            frac = min(1.0, (k - onset + 1) / 3) if gradual else 1.0
            extra_nf = nf0 * uplift * frac
            nf += extra_nf
            loss += extra_nf * 24 * rng.uniform(0.6, 1.1)
        if kind in ("heat", "heat_leak") and k >= days - 2:
            surge = rng.uniform(0.05, 0.15)
            cons *= 1 + surge
        if kind == "billing" and k == days - 1:
            cons *= 1 + rng.uniform(0.15, 0.5)
            loss -= cons * 0.25
            flags = ["billing_batch"] if rng.random() < 0.7 else ["ok"]  # flag missing 30% of the time
        inflow = cons + loss if kind != "billing" or k != days - 1 else series[-1]["inflow"] * (1 + rng.normal(0, 0.005))
        series.append({"ts": (t0 + timedelta(days=k)).strftime("%Y-%m-%dT%H:%M:%SZ"), "cons": cons, "nf": min(nf, inflow / 24 * 0.97),
                       "inflow": inflow, "flags": flags, "generated": True})
    label = int(kind in ("leak", "heat_leak", "stale_leak", "small_leak"))
    if kind in ("stale_leak", "stale_normal"):  # the feed froze: last row repeats older readings, flagged stale
        series[-1] = {**series[-3], "ts": series[-1]["ts"], "flags": ["stale", "estimated"]}
    t = analyze_series(series, with_iforest=False)
    day = t["day"]
    # hydraulic observations conditional on truth
    p_event = rng.random() < (0.55 if label else 0.10 if kind != "heat" else 0.35)
    pressure = rng.uniform(0.3, 0.9) if p_event else 0.0
    demand = day["demand_surge"]
    wo_leak = rng.choice([0, 0.4, 0.7, 1.0], p=[0.6, 0.15, 0.15, 0.1] if label else [0.85, 0.08, 0.05, 0.02])
    wo_age = rng.uniform(0, 1) if wo_leak else 0.0
    # reports conditional on truth
    if kind == "flood":
        n_unique = int(rng.integers(2, 7)); eff = rng.uniform(1.2, 3.5); social = rng.uniform(0.6, 0.95); amp = 1.0
    elif label:
        n_unique = int(rng.poisson(1.5)); eff = n_unique * rng.uniform(0.3, 1.0); social = rng.uniform(0, 0.9) if n_unique else 0.0; amp = float(rng.random() < 0.15)
    else:
        n_unique = int(rng.poisson(0.6)); eff = n_unique * rng.uniform(0.3, 0.9); social = rng.uniform(0, 0.8) if n_unique else 0.0; amp = 0.0
    flags = set(series[-1]["flags"])
    fv = {"nf_z": day["nf_z"], "nf_uplift_pct": day["nf_uplift_pct"], "loss_z": day["loss_z"], "cons_z": day["cons_z"],
          "inflow_z": day["inflow_z"], "billing_artifact": day["billing_artifact"], "demand_surge": demand,
          "cusum_stat": t["cusum"]["stat"], "trend_pct": t["trend_pct_per_day"], "pressure_signal": pressure,
          "unexplained_by_demand": pressure * (1 - demand), "wo_leak_support": wo_leak, "wo_age_factor": wo_age,
          "effective_reports": eff, "n_unique_reports": n_unique, "social_share": social, "amplified": amp}
    return fv, label, kind


def build_dataset(n=4000, seed=11):
    rng = np.random.default_rng(seed)
    X, y, kinds = [], [], []
    for _ in range(n):
        kind = rng.choice(KINDS, p=PROBS)
        fv, label, k = simulate_episode(rng, kind)
        X.append([fv[f] for f in FEATURES]); y.append(label); kinds.append(k)
    return np.array(X, float), np.array(y), np.array(kinds)


PARAMS = {"objective": "binary", "learning_rate": 0.05, "num_leaves": 15, "min_data_in_leaf": 30,
          "feature_fraction": 0.8, "bagging_fraction": 0.8, "bagging_freq": 1, "lambda_l2": 1.0, "verbose": -1,
          "seed": 7}


def main():
    t_start = time.time()
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    X, y, kinds = build_dataset()
    skf = StratifiedKFold(5, shuffle=True, random_state=0)
    oof = np.zeros(len(y))
    for tr, va in skf.split(X, y):
        m = lgb.train(PARAMS, lgb.Dataset(X[tr], y[tr], feature_name=FEATURES), num_boost_round=300)
        oof[va] = m.predict(X[va])
    per_kind = {}
    for k in KINDS:
        mask = kinds == k
        per_kind[k] = {"n": int(mask.sum()), "mean_p_loss": round(float(oof[mask].mean()), 3),
                       "accuracy@0.5": round(float(((oof[mask] > 0.5) == y[mask]).mean()), 3)}
    # baseline comparison: single global anomaly score (night-flow z only) = "not sufficient" per brief
    nfz = X[:, FEATURES.index("nf_z")]
    metrics = {"cv_auc": round(roc_auc_score(y, oof), 4), "cv_pr_auc": round(average_precision_score(y, oof), 4),
               "cv_brier": round(brier_score_loss(y, oof), 4), "baseline_nf_z_only_auc": round(roc_auc_score(y, nfz), 4),
               "n_episodes": int(len(y)), "positive_rate": round(float(y.mean()), 3), "per_kind": per_kind}
    model = lgb.train(PARAMS, lgb.Dataset(X, y, feature_name=FEATURES), num_boost_round=300)
    model.save_model(str(MODEL_DIR / "loss_model.txt"))
    imp = dict(zip(FEATURES, model.feature_importance("gain").round(1).tolist()))
    meta = {"model_version": f"lgbm-loss-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M')}", "features": FEATURES,
            "params": PARAMS, "metrics": metrics, "feature_importance_gain": dict(sorted(imp.items(), key=lambda kv: -kv[1])),
            "trained_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "train_seconds": round(time.time() - t_start, 1)}
    with open(MODEL_DIR / "loss_model_meta.json", "w") as f:
        json.dump(meta, f, indent=2)
    # hydraulic role weights: logistic regression on its own inputs only
    hcols = ["pressure_signal", "unexplained_by_demand", "wo_leak_support", "wo_age_factor"]
    Xh = X[:, [FEATURES.index(c) for c in hcols]]
    lr = LogisticRegression(C=1.0).fit(Xh, y)
    hw = {"bias": float(lr.intercept_[0]), "pressure": float(lr.coef_[0][0]), "unexplained": float(lr.coef_[0][1]),
          "wo_leak": float(lr.coef_[0][2]), "wo_age": float(lr.coef_[0][3])}
    with open(MODEL_DIR / "hydraulic_weights.json", "w") as f:
        json.dump({"weights": hw, "cv_auc_hydraulic_only": round(roc_auc_score(y, lr.predict_proba(Xh)[:, 1]), 4)}, f, indent=2)
    print(json.dumps({"metrics": metrics, "hydraulic_weights": hw, "top_features": list(meta["feature_importance_gain"])[:8]}, indent=2))


if __name__ == "__main__":
    main()
