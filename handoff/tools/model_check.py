"""Evaluate the shipped model on fresh draws from its training simulator."""
import json

import numpy as np
from sklearn.metrics import brier_score_loss, roc_auc_score

from app.roles.impact import FEATURES, load_model
from app.train import build_dataset


def reliability_bins(y, p):
    groups = np.minimum((p * 5).astype(int), 4)
    rows = []
    for i in range(5):
        mask = groups == i
        if mask.any():
            rows.append({"lower": i / 5, "upper": (i + 1) / 5, "count": int(mask.sum()),
                         "mean_probability": round(float(p[mask].mean()), 4),
                         "observed_fraction": round(float(y[mask].mean()), 4)})
    return rows


def main():
    seed = 7919
    features, labels, conditions = build_dataset(n=1000, seed=seed)
    booster, meta = load_model()
    assert booster.feature_name() == FEATURES
    probabilities = booster.predict(features)
    stale = np.isin(conditions, ["stale_leak", "stale_normal"])
    print(json.dumps({"model": meta["model_version"], "seed": seed, "n": len(labels),
                      "auc": round(roc_auc_score(labels, probabilities), 4),
                      "nf_z_auc": round(roc_auc_score(labels, features[:, FEATURES.index("nf_z")]), 4),
                      "brier": round(brier_score_loss(labels, probabilities), 4),
                      "stale_n": int(stale.sum()), "stale_brier": round(brier_score_loss(labels[stale], probabilities[stale]), 4),
                      "reliability": reliability_bins(labels, probabilities)}, indent=2))


if __name__ == "__main__":
    main()
