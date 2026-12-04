"""Orchestrates: snapshot → roles (each isolated) → fusion → ranking → explanations → dispatch proposal.
Results are cached per (data_version, fault state). The last good result is also persisted to disk so the API can
serve a read-only cached snapshot if the database becomes unavailable."""
import json
import os
import tempfile
import threading
import time
from pathlib import Path

from . import db, economics, explain, fusion, modelops, optimizer
from .config import APP_VERSION, POLICY_VERSION, VAR_DIR
from .db import Faults
from .logging_setup import log_event, log_warn
from .metrics_prom import (FUSION_LAT, FUSION_RUNS, QUEUE_DEGRADED, QUEUE_REVIEW, ROLE_LAT, ROLE_RUNS, ROLE_UP)
from .roles import hydraulic, impact, reports, temporal
from .snapshot import load_snapshot
from .util import iso, utcnow

SNAPSHOT_FILE = VAR_DIR / "last_ranking_snapshot.json"
_lock = threading.Lock()
_cache = {"key": None, "result": None}
ROLE_NAMES = ["temporal", "hydraulic", "reports", "impact"]


def _run_role(name, fn, *args):
    if name in Faults.roles_down:
        ROLE_RUNS.labels(role=name, outcome="down").inc()
        ROLE_UP.labels(role=name).set(0)
        return None, f"{name} role unavailable (fault injected)"
    t0 = time.perf_counter()
    try:
        out = fn(*args)
        ROLE_RUNS.labels(role=name, outcome="ok").inc()
        ROLE_UP.labels(role=name).set(1)
        return out, None
    except Exception as e:  # one role failing must not take the platform down
        ROLE_RUNS.labels(role=name, outcome="error").inc()
        ROLE_UP.labels(role=name).set(0)
        log_warn("pipeline", "role failed", role=name, error=str(e))
        return None, f"{name} role error: {e}"
    finally:
        ROLE_LAT.labels(role=name).observe(time.perf_counter() - t0)


def compute(force=False):
    key = (db.kv_get("data_version", 0), json.dumps(Faults.as_dict(), sort_keys=True))
    with _lock:
        if not force and _cache["key"] == key and _cache["result"] is not None:
            FUSION_RUNS.labels(mode="cached").inc()
            return _cache["result"]
        t0 = time.perf_counter()
        snap = load_snapshot()
        role_status = {}
        t_out, err = _run_role("temporal", temporal.run, snap); role_status["temporal"] = err or "ok"
        h_out, err = _run_role("hydraulic", hydraulic.run, snap, t_out or {}); role_status["hydraulic"] = err or "ok"
        r_out, err = _run_role("reports", reports.run, snap); role_status["reports"] = err or "ok"
        i_res, err = _run_role("impact", impact.run, snap, t_out or {}, h_out or {}, r_out or {}); role_status["impact"] = err or "ok"
        i_out, model_ok, model_err = i_res if i_res else ({}, False, err)
        meta = impact.model_meta()
        model_version = meta["model_version"] if meta and model_ok else None
        role_status["loss_model"] = "ok" if model_ok else (model_err or "unavailable")

        last_good = db.kv_get("last_good_scores", {}) or {}
        items = []
        for dma_id, dma in snap.dmas.items():
            t = (t_out or {}).get(dma_id) if t_out is not None else None
            h = (h_out or {}).get(dma_id) if h_out is not None else None
            r = (r_out or {}).get(dma_id) if r_out is not None else None
            i = i_out.get(dma_id) if i_res is not None else None
            if i is not None and model_version:
                i["model_version"] = model_version
            it = fusion.fuse_one(dma, t, h, r, i, frozen_prev=last_good.get(dma_id))
            try:
                it["economics"] = economics.for_dma(dma, t, i, snap)
            except Exception as exc:  # the economics view must never take the ranking down
                it["economics"] = None
                log_warn("pipeline", "economics unavailable", dma_id=dma_id, error=str(exc))
            it["ood"] = [o["feature"] for o in ((i or {}).get("ood_features") or [])]
            it["_roles"] = {"temporal": t, "hydraulic": h, "reports": r, "impact": i}
            items.append(it)
        items.sort(key=lambda x: (-x["priority_score"], -x["confidence"]))
        for k, it in enumerate(items, 1):
            it["rank"] = k
            ro = it["_roles"]
            it["explanation"] = explain.build(it, ro["temporal"], ro["hydraulic"], ro["reports"], ro["impact"])
            try:
                from . import inbox
                it["plain"] = {"gist": inbox.gist(it), "facts": inbox.facts(it), "do": inbox.DO.get(it["action"], it["action_label"]),
                               "sure": inbox.SURE.get(it["confidence_band"], it["confidence_band"]),
                               "check": inbox.why_check(it.get("review_reasons"))}
            except Exception as exc:  # plain wording is a convenience; never let it break the ranking
                it["plain"] = None
                log_warn("pipeline", "plain summary unavailable", dma_id=it["dma_id"], error=str(exc))
        new_good = dict(last_good)
        for it in items:
            if it["feed_status"] not in ("stale", "offline"):
                new_good[it["dma_id"]] = {"score": it["priority_score"], "as_of": iso(snap.as_of)}
        try:  # districts a crew just finished are not proposed again until new readings arrive
            from .cases import handled
            done = handled()
        except Exception:
            done = {}
        plan = optimizer.propose([it for it in items if it["dma_id"] not in done], snap.crews, snap.as_of)
        degraded = [it["dma_id"] for it in items if it["feed_status"] in ("stale", "offline") or "stale_metrics" in [c["type"] for c in it["conflicts"]]]
        result = {
            "as_of": iso(snap.as_of), "computed_at": iso(utcnow()), "data_version": snap.data_version,
            "policy_version": POLICY_VERSION, "model_version": model_version or "fallback", "app_version": APP_VERSION,
            "global_ingest_status": snap.global_ingest_status, "faults": Faults.as_dict(), "role_status": role_status,
            "mode": "degraded" if (degraded or not model_ok or any(v != "ok" for v in role_status.values())) else "normal",
            "degraded_dmas": degraded, "items": items, "dispatch_plan": plan,
            "city": economics.city_summary(items),
            "reports_review": [{"report_id": a["report_id"], "text": a["text"], "reason": a["location"]["notes"],
                                "candidates": a["location"].get("candidates")} for a in snap.extras.get("reports_review", [])],
            "reports_annotated": snap.extras.get("reports_annotated", []),
            "pipeline_ms": None,
        }
        elapsed = time.perf_counter() - t0
        result["pipeline_ms"] = round(elapsed * 1000, 1)
        FUSION_LAT.observe(elapsed)
        FUSION_RUNS.labels(mode="fresh").inc()
        QUEUE_REVIEW.set(sum(1 for it in items if it["review_required"]))
        QUEUE_DEGRADED.set(len(degraded))
        try:
            modelops.log_predictions(result)
        except Exception as e:
            log_warn("pipeline", "could not write prediction log", error=str(e))
        try:
            db.kv_set("last_good_scores", new_good)
            with db.tx() as conn:
                for it in items[:5]:
                    db.add_event("fusion_decision", {"dma_id": it["dma_id"], "rank": it["rank"], "score": it["priority_score"],
                                                     "confidence": it["confidence"], "review_required": it["review_required"],
                                                     "hypotheses": it["hypotheses"], "action": it["action"],
                                                     "policy": POLICY_VERSION, "ranker": it["ranker"]}, conn)
        except Exception as e:
            log_warn("pipeline", "could not persist fusion events", error=str(e))
        log_event("fusion", "ranking computed", as_of=result["as_of"], mode=result["mode"], ms=result["pipeline_ms"],
                  top=[(it["dma_id"], it["priority_score"], it["confidence_band"]) for it in items[:3]],
                  review_required=sum(1 for it in items if it["review_required"]), roles=role_status)
        try:
            _publish_snapshot(result)
        except OSError as exc:
            log_warn("pipeline", "could not publish fallback snapshot", error=str(exc))
        _cache.update(key=key, result=result)
        return result


def public(result, include_roles=False):
    out = {k: v for k, v in result.items() if k not in ("items", "reports_annotated")}
    out["items"] = [{k: v for k, v in it.items() if include_roles or k != "_roles"} for it in result["items"]]
    return out


def _publish_snapshot(result):
    payload = json.dumps(public(result), ensure_ascii=False, default=str)
    fd, filename = tempfile.mkstemp(dir=SNAPSHOT_FILE.parent, prefix=".ranking-", suffix=".tmp")
    path = Path(filename)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as staged:
            staged.write(payload)
        path.replace(SNAPSHOT_FILE)
    finally:
        path.unlink(missing_ok=True)


def cached_snapshot():
    try:
        return json.loads(SNAPSHOT_FILE.read_text())
    except Exception:
        return None


def invalidate():
    with _lock:
        _cache.update(key=None, result=None)
