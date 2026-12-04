"""Model operations: the system around the prediction.

A model in production needs more than a good AUC. This module gives the loss model a lifecycle:

  * prediction log: every fresh ranking writes one row per DMA (model version, P(loss), score, confidence, features),
    so any past decision can be explained and re-scored later;
  * out-of-distribution check: each live feature vector is compared with the range the model was trained on
    (0.5th to 99.5th percentile). Features outside it are flagged on the item, because the model is extrapolating there;
  * champion and challenger: a challenger is trained on fresh simulated episodes plus every field outcome crews have
    reported (real labels, weighted up), then both models are scored on the same held-out test set and the same
    day-by-day benchmark;
  * promotion gate: the challenger may only be promoted if it is not worse on that test, and only by a named person.
    Promotion and rollback are written to the audit trail and the ranking is recomputed immediately.

The shipped model in app/models is always the fallback champion; a reset returns to it.
"""
import json
import threading
import time
from datetime import datetime, timezone

import lightgbm as lgb
import numpy as np
from sklearn.metrics import brier_score_loss, roc_auc_score

from . import db
from .config import MODEL_DIR, VAR_DIR
from .roles import impact
from .roles.impact import FEATURES

REGISTRY = VAR_DIR / "model_registry"
RANGES_FILE = MODEL_DIR / "feature_ranges.json"
EVAL_SEED, EVAL_N, BENCH_SEED, BENCH_N = 4242, 1000, 777, 300
OUTCOME_WEIGHT = 25.0
LEAK = {"leak_repaired", "leak_found_needs_excavation", "leak_confirmed"}
NO_LEAK = {"no_fault_found", "false_positive", "meter_or_billing_issue", "billing_artifact_confirmed"}
_lock = threading.Lock()
_ranges = None
_eval_cache = {}


# ------------------------------------------------------------------ feature ranges and OOD
def feature_ranges():
    global _ranges
    if _ranges is None:
        if not RANGES_FILE.exists():
            from .train import build_dataset
            X, _, _ = build_dataset(n=2000, seed=11)
            r = {f: [round(float(np.percentile(X[:, k], 0.5)), 4), round(float(np.percentile(X[:, k], 99.5)), 4)]
                 for k, f in enumerate(FEATURES)}
            RANGES_FILE.write_text(json.dumps(r, indent=1))
        _ranges = json.loads(RANGES_FILE.read_text())
    return _ranges


def ood(fv):
    out = []
    for f, (lo, hi) in feature_ranges().items():
        v = fv.get(f)
        if v is None:
            continue
        if v < lo or v > hi:
            out.append({"feature": f, "value": round(float(v), 3), "train_range": [lo, hi]})
    return out


# ------------------------------------------------------------------ prediction log
def log_predictions(result):
    rows = []
    for it in result["items"]:
        im = (it.get("_roles") or {}).get("impact") or {}
        rows.append((result["computed_at"], result["as_of"], result["data_version"], it["dma_id"], result["model_version"],
                     im.get("loss_probability"), it["priority_score"], it["confidence"], it["rank"],
                     json.dumps(im.get("features") or {}), json.dumps([o["feature"] for o in im.get("ood_features") or []])))
    from .metrics_prom import MODEL_OOD, PREDICTIONS
    MODEL_OOD.set(sum(1 for r in rows if r[-1] != "[]"))
    PREDICTIONS.inc(len(rows))
    with db.tx() as conn:
        conn.executemany("""INSERT INTO prediction_log(ts,as_of,data_version,dma_id,model_version,p_loss,score,confidence,
                            rank,features,ood) VALUES(?,?,?,?,?,?,?,?,?,?,?)""", rows)


def recent_predictions(limit=40):
    rows = db.query("SELECT * FROM prediction_log ORDER BY id DESC LIMIT ?", (limit,))
    for r in rows:
        r["ood"] = json.loads(r["ood"] or "[]")
        r.pop("features", None)
    return rows


# ------------------------------------------------------------------ labelled outcomes from the field
def labelled_outcomes():
    """Each resolved case becomes (features the model saw before the crew went, what the crew found)."""
    out = []
    for c in db.query("SELECT * FROM cases WHERE resolution IS NOT NULL"):
        label = 1 if c["resolution"] in LEAK else 0 if c["resolution"] in NO_LEAK else None
        if label is None:
            continue
        p = db.query_one("SELECT features, p_loss, model_version, ts FROM prediction_log WHERE dma_id=? AND ts<=? "
                         "ORDER BY id DESC LIMIT 1", (c["dma_id"], c["updated_at"]))
        if not p:
            continue
        fv = json.loads(p["features"])
        if not fv:
            continue
        out.append({"case_id": c["case_id"], "dma_id": c["dma_id"], "label": label, "resolution": c["resolution"],
                    "p_loss_at_decision": p["p_loss"], "model_version": p["model_version"], "features": fv})
    return out


# ------------------------------------------------------------------ registry
def _active_version():
    return db.kv_get("active_model")


def restore_active():
    """Called at startup and after reset: point the impact role at the promoted model, or the shipped one."""
    v = _active_version()
    d = REGISTRY / v if v else None
    impact.set_active_dir(d if d and (d / "loss_model.txt").exists() else None)


def _meta(d):
    return json.loads((d / "loss_model_meta.json").read_text())


def champion_meta():
    _, meta = impact.load_model()
    return meta


def list_challengers():
    if not REGISTRY.exists():
        return []
    out = []
    for d in sorted(REGISTRY.iterdir(), reverse=True):
        if (d / "loss_model_meta.json").exists():
            m = _meta(d)
            out.append({k: m.get(k) for k in ("model_version", "trained_at", "trained_on", "evaluation", "gate", "parent")})
    return out[:10]


# ------------------------------------------------------------------ evaluation
def _eval_set():
    if "sim" not in _eval_cache:
        from .train import build_dataset
        X, y, kinds = build_dataset(n=EVAL_N, seed=EVAL_SEED)
        _eval_cache["sim"] = (X, y, kinds)
    return _eval_cache["sim"]


def evaluate(model, outcomes):
    from .benchmark import run_benchmark
    X, y, kinds = _eval_set()
    p = model.predict(X)
    stale = np.isin(kinds, ["stale_leak", "stale_normal"])
    b = run_benchmark(n=BENCH_N, seed=BENCH_SEED, model=model)["results"]["aquasentinel_confirmed"]
    res = {"heldout_auc": round(float(roc_auc_score(y, p)), 4), "heldout_brier": round(float(brier_score_loss(y, p)), 4),
           "heldout_stale_brier": round(float(brier_score_loss(y[stale], p[stale])), 4) if stale.any() else None,
           "benchmark_recall": b["recall"], "benchmark_false_alarm_rate": b["false_alarm_rate"],
           "benchmark_net_tk": b["net_economic_score_tk"],
           "heldout": f"{EVAL_N} simulated episodes seed {EVAL_SEED}; benchmark {BENCH_N} districts seed {BENCH_SEED}"}
    if outcomes:
        Xo = np.array([[o["features"].get(f, 0.0) for f in FEATURES] for o in outcomes])
        po = model.predict(Xo)
        res["field_outcomes"] = len(outcomes)
        res["field_accuracy"] = round(float(((po >= 0.5).astype(int) == np.array([o["label"] for o in outcomes])).mean()), 3)
    return res


def gate(champ, chall):
    checks = [
        ("held-out AUC not lower by more than 0.005", chall["heldout_auc"] >= champ["heldout_auc"] - 0.005),
        ("benchmark false alarm rate not higher by more than 1 point", chall["benchmark_false_alarm_rate"] <= champ["benchmark_false_alarm_rate"] + 0.01),
        ("benchmark recall not lower by more than 1 point", chall["benchmark_recall"] >= champ["benchmark_recall"] - 0.01),
        ("benchmark net value not lower by more than 2%", chall["benchmark_net_tk"] >= champ["benchmark_net_tk"] * 0.98),
    ]
    return {"passed": all(ok for _, ok in checks), "checks": [{"rule": r, "ok": bool(ok)} for r, ok in checks]}


# ------------------------------------------------------------------ train, promote, rollback
def train_challenger(actor, actor_role):
    from .train import PARAMS, build_dataset
    with _lock:
        t0 = time.time()
        seed = int(time.time()) % 100000
        X, y, _ = build_dataset(n=4000, seed=seed)
        w = np.ones(len(y))
        outcomes = labelled_outcomes()
        if outcomes:
            Xo = np.array([[o["features"].get(f, 0.0) for f in FEATURES] for o in outcomes])
            X = np.vstack([X, Xo])
            y = np.concatenate([y, [o["label"] for o in outcomes]])
            w = np.concatenate([w, np.full(len(outcomes), OUTCOME_WEIGHT)])
        model = lgb.train(PARAMS, lgb.Dataset(X, y, weight=w, feature_name=FEATURES), num_boost_round=300)
        champ_model, champ = impact.load_model()
        e_champ = evaluate(champ_model, outcomes)
        e_chall = evaluate(model, outcomes)
        version = f"lgbm-loss-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-c"
        d = REGISTRY / version
        d.mkdir(parents=True, exist_ok=True)
        model.save_model(str(d / "loss_model.txt"))
        imp = dict(zip(FEATURES, model.feature_importance("gain").round(1).tolist()))
        meta = {"model_version": version, "features": FEATURES, "params": PARAMS, "parent": champ.get("model_version"),
                "trained_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "trained_on": {"simulated_episodes": 4000, "simulation_seed": seed, "field_outcomes": len(outcomes),
                               "field_outcome_weight": OUTCOME_WEIGHT},
                "metrics": champ.get("metrics"), "feature_importance_gain": dict(sorted(imp.items(), key=lambda kv: -kv[1])),
                "evaluation": {"champion": e_champ, "challenger": e_chall}, "gate": gate(e_champ, e_chall),
                "train_seconds": round(time.time() - t0, 1), "requested_by": actor}
        (d / "loss_model_meta.json").write_text(json.dumps(meta, indent=2))
        with db.tx() as conn:
            from .cases import audit
            audit(conn, "model", version, "challenger_trained", actor, actor_role, None, "challenger",
                  {"field_outcomes": len(outcomes), "gate_passed": meta["gate"]["passed"],
                   "challenger_net_tk": e_chall["benchmark_net_tk"], "champion_net_tk": e_champ["benchmark_net_tk"]})
        return meta


class GateError(Exception):
    pass


def promote(version, actor, actor_role):
    d = REGISTRY / version
    if not (d / "loss_model_meta.json").exists():
        raise FileNotFoundError(version)
    meta = _meta(d)
    if not meta["gate"]["passed"]:
        raise GateError("challenger did not pass the promotion gate: " +
                        "; ".join(c["rule"] for c in meta["gate"]["checks"] if not c["ok"]))
    prev = champion_meta().get("model_version")
    db.kv_set("active_model", version)
    restore_active()
    with db.tx() as conn:
        from .cases import audit
        audit(conn, "model", version, "promoted", actor, actor_role, prev, version, {"gate": meta["gate"]})
        db.bump_data_version(conn)
    return {"active": version, "previous": prev}


def rollback(actor, actor_role):
    prev = champion_meta().get("model_version")
    db.kv_set("active_model", None)
    restore_active()
    now = champion_meta().get("model_version")
    with db.tx() as conn:
        from .cases import audit
        audit(conn, "model", now, "rolled_back", actor, actor_role, prev, now, {})
        db.bump_data_version(conn)
    return {"active": now, "previous": prev}


def status():
    meta = champion_meta()
    shipped = json.loads((MODEL_DIR / "loss_model_meta.json").read_text())
    return {"champion": {"model_version": meta.get("model_version"), "trained_at": meta.get("trained_at"),
                         "trained_on": meta.get("trained_on") or {"simulated_episodes": (meta.get("metrics") or {}).get("n_episodes"),
                                                                  "field_outcomes": 0},
                         "is_shipped": meta.get("model_version") == shipped.get("model_version"),
                         "evaluation": (meta.get("evaluation") or {}).get("challenger")},
            "shipped_version": shipped.get("model_version"),
            "challengers": list_challengers(),
            "labelled_outcomes": len(labelled_outcomes()),
            "predictions_logged": (db.query_one("SELECT COUNT(*) n FROM prediction_log") or {}).get("n", 0),
            "recent_predictions": recent_predictions(24),
            "history": [dict(r, details=json.loads(r["details"] or "{}")) for r in
                        db.query("SELECT * FROM audit_log WHERE entity_type='model' ORDER BY id DESC LIMIT 20")],
            "feature_ranges": feature_ranges()}
