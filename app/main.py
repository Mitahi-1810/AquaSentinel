"""AquaSentinel API: FastAPI service exposing ingest, ranking, cases, scenarios, health and metrics."""
import csv
import io
import json
import os
import threading
import time
from pathlib import Path
from typing import Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field

from . import cases, db, ingest, live, permissions, pipeline, scenarios
from .config import ADMIN_TOKEN, APP_VERSION, DATA_PACK, INBOX_DIR, MODEL_DIR, POLICY_VERSION, VAR_DIR, WATCH_INBOX
from .db import DBUnavailable, Faults
from .logging_setup import log_event, log_warn, setup_logging
from .metrics_prom import HTTP_LAT, HTTP_REQS, SNAPSHOT_SERVED
from .roles import impact

setup_logging()
app = FastAPI(title="AquaSentinel: NRW & Leak Prioritization Command Platform", version=APP_VERSION)
STATIC = Path(__file__).parent / "static"
ROLES = {"coordinator", "crew_lead", "nrw_analyst", "system"}
STARTED = time.time()


# ---------------------------------------------------------------- middleware / errors
@app.middleware("http")
async def observe(request: Request, call_next):
    t0 = time.perf_counter()
    path = request.scope.get("route").path if request.scope.get("route") else request.url.path
    try:
        resp = await call_next(request)
    except Exception:
        HTTP_REQS.labels(request.method, request.url.path, "500").inc()
        raise
    route = request.scope.get("route")
    path = route.path if route else ("/static" if request.url.path.startswith("/static") else "other")
    HTTP_REQS.labels(request.method, path, str(resp.status_code)).inc()
    HTTP_LAT.labels(request.method, path).observe(time.perf_counter() - t0)
    resp.headers["X-Policy-Version"] = POLICY_VERSION
    return resp


@app.exception_handler(DBUnavailable)
async def db_down_handler(request: Request, exc: DBUnavailable):
    log_warn("api", "database unavailable", path=request.url.path, error=str(exc))
    if request.method == "GET":
        snap = pipeline.cached_snapshot()
        if snap is not None and request.url.path in ("/api/queue", "/api/system"):
            SNAPSHOT_SERVED.inc()
            snap.update(mode="read_only_cached", cached=True, notice="Database unavailable: serving last cached ranking snapshot (read-only). Writes are disabled; retry later.")
            return JSONResponse(snap, status_code=200, headers={"X-Degraded": "cached-snapshot"})
    return JSONResponse({"error": "database unavailable", "detail": str(exc), "retry_after_s": 5, "read_only": True},
                        status_code=503, headers={"Retry-After": "5"})


@app.exception_handler(permissions.Denied)
async def denied_err(request: Request, exc: permissions.Denied):
    return JSONResponse({"error": str(exc)}, status_code=403)


@app.exception_handler(cases.CaseError)
async def case_err(request: Request, exc: cases.CaseError):
    return JSONResponse({"error": str(exc)}, status_code=exc.code)


def actor(x_actor: Optional[str] = Header(None), x_actor_role: Optional[str] = Header(None)):
    role = (x_actor_role or "coordinator").lower()
    if role not in ROLES:
        raise HTTPException(400, f"X-Actor-Role must be one of {sorted(ROLES)}")
    name = (x_actor or f"{role}-1")[:60]
    return {"name": name, "role": role}


def admin(x_admin_token: Optional[str] = Header(None)):
    if ADMIN_TOKEN and x_admin_token != ADMIN_TOKEN:
        raise HTTPException(401, "admin token required (X-Admin-Token)")


# ---------------------------------------------------------------- lifecycle
def _watch_inbox():
    """File watcher: drop a CSV/JSON into var/inbox/ and it is ingested; processed files move to inbox/processed or rejected."""
    (INBOX_DIR / "processed").mkdir(exist_ok=True)
    (INBOX_DIR / "rejected").mkdir(exist_ok=True)
    while True:
        try:
            for p in sorted(INBOX_DIR.glob("*")):
                if not p.is_file():
                    continue
                res = ingest_path(p, source=f"inbox:{p.name}")
                dest = "processed" if res.get("accepted", 0) and not res.get("error") else "rejected"
                p.rename(INBOX_DIR / dest / f"{int(time.time())}_{p.name}")
                log_event("watcher", "inbox file ingested", file=p.name, result={k: v for k, v in res.items() if k != "rejections"})
        except Exception as e:
            log_warn("watcher", "inbox error", error=str(e))
        time.sleep(3)


@app.on_event("startup")
def startup():
    db.init_schema()
    live.start_watcher()
    if not db.query("SELECT 1 FROM dma_master LIMIT 1") or os.environ.get("RESET_ON_START") == "1":
        log_event("api", "empty database: bootstrapping baseline from Data_Pack", data_pack=str(DATA_PACK))
        scenarios.bootstrap()
    try:
        from . import modelops
        modelops.restore_active()
        impact.load_model()
        modelops.feature_ranges()
    except Exception as e:
        log_warn("api", "loss model not loaded; fallback ranker will be used", error=str(e))
    pipeline.compute()
    if WATCH_INBOX:
        threading.Thread(target=_watch_inbox, daemon=True).start()
    log_event("api", "AquaSentinel started", version=APP_VERSION, policy=POLICY_VERSION)


# ---------------------------------------------------------------- health / metrics
@app.get("/health")
def health():
    return {"status": "ok", "uptime_s": round(time.time() - STARTED), "version": APP_VERSION}


@app.get("/ready")
def ready():
    checks = {}
    try:
        db.query("SELECT 1")
        checks["database"] = "ok"
    except Exception as e:
        checks["database"] = f"down: {e}"
    try:
        res = pipeline.compute()
        checks.update({f"role:{k}": v for k, v in res["role_status"].items()})
        checks["ingest"] = res["global_ingest_status"]
        checks["degraded_dmas"] = res["degraded_dmas"]
        checks["as_of"] = res["as_of"]
    except Exception as e:
        checks["pipeline"] = f"error: {e}"
    ok = checks.get("database") == "ok" and "pipeline" not in checks
    status = "ready" if ok and all(v == "ok" for k, v in checks.items() if k.startswith("role:")) else ("degraded" if ok else "not_ready")
    return JSONResponse({"status": status, "checks": checks, "faults": Faults.as_dict()}, status_code=200 if ok else 503)


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


# ---------------------------------------------------------------- queue / dma
@app.get("/api/benchmark")
def benchmark():
    """Detector benchmark against the methods utilities run today. Regenerate with python -m app.benchmark."""
    path = MODEL_DIR / "benchmark.json"
    if not path.exists():
        raise HTTPException(404, "benchmark not generated; run python -m app.benchmark")
    return json.loads(path.read_text())


@app.get("/api/system")
def system():
    res = pipeline.compute()
    meta = impact.model_meta()
    return {k: res[k] for k in ("as_of", "computed_at", "data_version", "policy_version", "model_version", "app_version",
                                "global_ingest_status", "faults", "role_status", "mode", "degraded_dmas", "pipeline_ms")} | {
        "replayed": db.kv_get("replayed", []), "model_metrics": (meta or {}).get("metrics"),
        "model_feature_importance": (meta or {}).get("feature_importance_gain"),
        "counts": {"metrics_rows": db.query_one("SELECT COUNT(*) n FROM dma_metrics")["n"],
                   "generated_rows": db.query_one("SELECT COUNT(*) n FROM dma_metrics WHERE source='generated'")["n"],
                   "reports": db.query_one("SELECT COUNT(*) n FROM citizen_reports")["n"],
                   "rejected_rows": db.query_one("SELECT COUNT(*) n FROM ingest_rejects")["n"]}}


_queue_cache = {"key": None, "body": None}


@app.get("/api/queue")
def queue(fresh: bool = False, limit: int = 50):
    """Prioritization API. The serialized response is cached per (data_version, fault state) and invalidated by any
    ingest, scenario or case change; ?fresh=true forces a full recompute of all roles and fusion."""
    key = (db.kv_get("data_version", 0), json.dumps(Faults.as_dict(), sort_keys=True), limit)
    if not fresh and _queue_cache["key"] == key:
        return Response(_queue_cache["body"], media_type="application/json", headers={"X-Cache": "hit"})
    body = json.dumps(_queue_payload(fresh, limit), ensure_ascii=False, default=str).encode()
    _queue_cache.update(key=key, body=body)
    return Response(body, media_type="application/json", headers={"X-Cache": "miss"})


def _queue_payload(fresh, limit):
    res = pipeline.compute(force=fresh)
    out = pipeline.public(res)
    out["items"] = [{k: v for k, v in it.items() if k != "explanation"} | {"explanation": it["explanation"]} for it in out["items"][:limit]]
    open_cases = {c["dma_id"]: c for c in cases.list_cases() if c["status"] != "closed"}
    for it in out["items"]:
        c = open_cases.get(it["dma_id"])
        it["case"] = {k: c[k] for k in ("case_id", "status", "owner", "assigned_to", "sent_to", "next_step")} if c else None
    done = cases.handled()
    from . import inbox
    for it in out["items"]:
        it["handled"] = done.get(it["dma_id"])
        try:
            it["needs_check"] = inbox.needs_check(it, open_cases.get(it["dma_id"]), done)
        except Exception:
            it["needs_check"] = bool(it.get("review_required"))
    return out


_detail_lock = threading.Lock()
_detail_generation = None
_detail_bodies = {}


@app.get("/api/dma/{dma_id}")
def dma_detail(dma_id: str):
    global _detail_generation
    res = pipeline.compute()
    with _detail_lock:
        if _detail_generation is not res:
            _detail_generation = res
            _detail_bodies.clear()
        body = _detail_bodies.get(dma_id)
        hit = body is not None
        if not hit:
            body = JSONResponse(_dma_payload(res, dma_id)).body
            _detail_bodies[dma_id] = body
    return Response(body, media_type="application/json", headers={"X-Cache": "hit" if hit else "miss"})


def _dma_payload(res, dma_id):
    it = next((x for x in res["items"] if x["dma_id"] == dma_id), None)
    if it is None:
        raise HTTPException(404, f"unknown DMA {dma_id}")
    roles = it["_roles"]
    reports = [a for a in res["reports_annotated"] if a.get("dma_id") == dma_id]
    return {"item": {k: v for k, v in it.items() if k != "_roles"}, "roles": roles, "reports": reports,
            "dma": db.query_one("SELECT * FROM dma_master WHERE dma_id=?", (dma_id,)),
            "observations": db.query("SELECT ts, metered_consumption_kl, night_flow_kl_h, inflow_kl, data_quality_flags, source, observed_ts FROM dma_metrics WHERE dma_id=? AND source!='generated' ORDER BY ts, id", (dma_id,)),
            "cases": [c for c in cases.list_cases() if c["dma_id"] == dma_id]}


TILE_DIR = VAR_DIR / "tile_cache"
TILE_URL = os.environ.get("TILE_URL", "https://tile.openstreetmap.org/{z}/{x}/{y}.png")
TILE_UA = "AquaSentinel/1.0 (water-loss operations console)"
_PIXEL = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000b49444154789c6360000200000500017a5eab3f0000000049454e44ae426082")  # 1x1 transparent PNG when offline


@app.get("/tiles/{z}/{x}/{y}.png")
def tile(z: int, x: int, y: int):
    """Basemap tiles through the app: each tile is fetched once and kept on disk, so a map that was opened
    while online keeps working if the venue or control room loses internet. Vector layers never depend on it."""
    if not (0 <= z <= 19 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise HTTPException(404, "no such tile")
    f = TILE_DIR / str(z) / str(x) / f"{y}.png"
    headers = {"Cache-Control": "public, max-age=604800"}
    if f.exists():
        return Response(f.read_bytes(), media_type="image/png", headers={**headers, "X-Tile": "cache"})
    import urllib.request
    url = TILE_URL.format(s="abcd"[(x + y) % 4], z=z, x=x, y=y)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": TILE_UA, "Referer": "http://localhost:8000/"})
        with urllib.request.urlopen(req, timeout=4, context=_tls()) as r:
            data = r.read()
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(f)
        return Response(data, media_type="image/png", headers={**headers, "X-Tile": "fetched"})
    except Exception:
        return Response(_PIXEL, media_type="image/png", headers={"Cache-Control": "no-store", "X-Tile": "offline"})


def _tls():
    import ssl
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _report_point(a, gaz, k):
    """GPS if the report had it; otherwise the gazetteer landmark it was matched to, nudged so stacked reports stay visible."""
    if a.get("lat") is not None and a.get("lon") is not None:
        return a["lat"], a["lon"], "gps"
    lm = gaz.get((a.get("landmark") or "").strip().lower())
    if lm is None and a.get("dma_id"):
        lm = next((g for g in gaz.values() if g["dma_id"] == a["dma_id"]), None)
    if lm is None:
        return None, None, None
    ang = (k * 2.399963) % 6.2832  # golden-angle spiral
    r = 0.00045 + 0.00012 * (k % 5)
    import math
    return lm["lat"] + r * math.sin(ang), lm["lon"] + r * math.cos(ang), "landmark"


@app.get("/api/map")
def map_layer():
    res = pipeline.compute()
    geo_path = DATA_PACK / "samples" / "dma_boundaries.geojson"
    geo = json.loads(geo_path.read_text()) if geo_path.exists() else {"features": []}
    items = {it["dma_id"]: it for it in res["items"]}
    dmas = db.query("SELECT * FROM dma_master")
    gaz = {}
    gpath = DATA_PACK / "samples" / "landmark_gazetteer.csv"
    if gpath.exists():
        for row in csv.DictReader(gpath.open(encoding="utf-8")):
            gaz[row["landmark"].strip().lower()] = {"landmark": row["landmark"], "dma_id": row["dma_id"],
                                                    "lat": float(row["lat"]), "lon": float(row["lon"])}

    dma_id_done = cases.handled()

    def dma_row(d):
        it = items[d["dma_id"]]
        ev = ((it.get("economics") or {}).get("event") or {})
        return {**d, "rank": it["rank"], "score": it["priority_score"], "band": it["confidence_band"],
                "confidence": it["confidence"], "feed": it["feed_status"], "hypotheses": it["hypotheses"],
                "action": it["action_label"], "review_required": it["review_required"],
                "cost_tk_day": ev.get("cost_of_waiting_tk_day"), "ood": it.get("ood", []),
                "case": (it.get("case") or {}).get("status"), "handled": dma_id_done.get(d["dma_id"]),
                "critical_near": [s["name"] for s in (((it.get("_roles") or {}).get("impact") or {}).get("critical_sites") or [])
                                  if s.get("within_radius")]}

    reports, per_dma = [], {}
    for k, a in enumerate(res["reports_annotated"]):
        lat, lon, how = _report_point(a, gaz, k)
        if a.get("dma_id"):
            c = per_dma.setdefault(a["dma_id"], {"total": 0, "unique": 0})
            c["total"] += 1
            c["unique"] += 0 if a.get("dup_of") else 1
        if lat is None:
            continue
        reports.append({"report_id": a["report_id"], "lat": lat, "lon": lon, "placed_by": how, "dma_id": a["dma_id"],
                        "dup": bool(a["dup_of"]), "dup_of": a.get("dup_of"), "text": a.get("text"), "channel": a.get("channel"),
                        "ts": a.get("ts"), "symptoms": a.get("symptoms") or []})

    centroids = {}
    for d in dmas:
        centroids.setdefault(d["zone_code"], []).append((d["centroid_lat"], d["centroid_lon"]))
    plan = res.get("dispatch_plan") or {}
    crews = []
    for n, c in enumerate(plan.get("crews") or []):
        pts = centroids.get(c.get("base_zone_code") or "")
        if not pts:
            continue
        lat = sum(p[0] for p in pts) / len(pts) - 0.0035 - 0.0011 * (n % 3)
        lon = sum(p[1] for p in pts) / len(pts) - 0.0045 + 0.0016 * (n % 3)
        crews.append({"crew_id": c["crew_id"], "crew_name": c["crew_name"], "crew_type": c.get("crew_type"),
                      "status": c.get("status"), "usable": c.get("usable"), "base_zone": c.get("base_zone_code"),
                      "lat": lat, "lon": lon, "base_is_approx": True})
    routes = [{"crew_id": x["crew_id"], "dma_id": x["dma_id"], "rank": x["rank"], "status": x["status"],
               "review_required": x.get("review_required")} for x in plan.get("assignments") or []]
    return {"dmas": [dma_row(d) for d in dmas], "polygons": geo.get("features", []), "sites": db.query("SELECT * FROM critical_sites"),
            "reports": reports, "report_counts": per_dma, "landmarks": list(gaz.values()), "crews": crews, "routes": routes,
            "impact_radius_m": 400, "basemap": {"attribution": "© OpenStreetMap contributors"}}


@app.get("/api/reports")
def reports_view():
    res = pipeline.compute()
    return {"reports": res["reports_annotated"], "needs_review": res["reports_review"]}


@app.get("/api/dispatch-plan")
def dispatch_plan():
    return pipeline.compute()["dispatch_plan"]


@app.get("/api/work-orders")
def work_orders():
    return db.query("SELECT * FROM work_orders ORDER BY opened_at")


# ---------------------------------------------------------------- cases
class CaseCreate(BaseModel):
    dma_id: str = Field(pattern=r"^DMA-[A-Z]{3}-[0-9]{3}$")
    title: Optional[str] = Field(None, max_length=200)


class CaseTransition(BaseModel):
    to_status: Literal["assigned", "acknowledged", "in_progress", "escalated", "resolved", "closed", "false_positive"]
    owner: Optional[str] = Field(None, max_length=60)
    assigned_to: Optional[str] = Field(None, max_length=60)
    sent_to: Optional[str] = Field(None, max_length=60)
    next_step: Optional[str] = Field(None, max_length=300)
    note: Optional[str] = Field(None, max_length=1000)
    resolution: Optional[str] = Field(None, max_length=200)
    confirm_review: bool = False


@app.get("/api/inbox")
def inbox_api(who=Depends(actor)):
    """Each person's to-do list in plain words: decisions for the coordinator, desk checks for the analyst, jobs for a crew."""
    from . import inbox
    return inbox.build(pipeline.compute(), who)


@app.get("/api/me")
def me_api(who=Depends(actor)):
    return permissions.me(who)


@app.get("/api/cases")
def list_cases_api():
    return cases.list_cases()


@app.post("/api/cases", status_code=201)
def create_case_api(body: CaseCreate, who=Depends(actor)):
    res = pipeline.compute()
    it = next((x for x in res["items"] if x["dma_id"] == body.dma_id), None)
    if it is None:
        raise HTTPException(404, "unknown DMA")
    permissions.check(who, "case.open")
    cid = cases.create_case(body.dma_id, who["name"], who["role"], item=it, title=body.title, sim_ts=res["as_of"])
    return {"case_id": cid}


@app.post("/api/cases/{case_id}/transition")
def transition_api(case_id: str, body: CaseTransition, who=Depends(actor)):
    case = db.query_one("SELECT * FROM cases WHERE case_id=?", (case_id,))
    if not case:
        raise HTTPException(404, "case not found")
    res = pipeline.compute()
    it = next((x for x in res["items"] if x["dma_id"] == case["dma_id"]), {})
    permissions.check(who, f"case.{body.to_status}", case)
    prev = cases.transition(case_id, body.to_status, who["name"], who["role"], owner=body.owner, assigned_to=body.assigned_to,
                            sent_to=body.sent_to, next_step=body.next_step, note=body.note, confirm_review=body.confirm_review,
                            review_required=bool(it.get("review_required")), sim_ts=res["as_of"], resolution=body.resolution)
    return {"case_id": case_id, "from": prev, "to": body.to_status}


@app.get("/api/cases/{case_id}/audit")
def case_audit_api(case_id: str):
    return cases.case_audit(case_id)


@app.get("/api/audit")
def audit_all(limit: int = 200):
    rows = db.query("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (min(limit, 1000),))
    for r in rows:
        r["details"] = json.loads(r["details"] or "{}")
    return rows


@app.get("/api/audit/export")
def audit_export():
    rows = db.query("SELECT * FROM audit_log ORDER BY id")
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()) if rows else ["id"])
    w.writeheader()
    w.writerows(rows)
    return PlainTextResponse(buf.getvalue(), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=case_audit_export.csv"})


# ---------------------------------------------------------------- ingest
ENTITY = Literal["dma_metrics", "citizen_reports", "work_orders", "pressure_events", "critical_sites", "crews",
                 "landmark_gazetteer", "dma_master"]


def ingest_path(p: Path, source: str):
    text = p.read_text(encoding="utf-8-sig")
    if p.suffix.lower() == ".json":
        obj = json.loads(text)
        if "sensors" in obj:
            return scenarios.apply_pressure_feed_status(obj, source)
        if "wo_id" in obj:
            return scenarios.apply_work_order_update(obj, source)
        return {"error": "unrecognised JSON payload", "accepted": 0}
    header = next(csv.reader(io.StringIO(text)), [])
    entity = ingest.guess_entity(header)
    if entity is None:
        return {"error": f"cannot infer entity from header {header}", "accepted": 0}
    return ingest.ingest_csv_text(entity, text, source)


@app.post("/api/ingest/{entity}")
async def ingest_api(entity: ENTITY, request: Request, file: Optional[UploadFile] = None, who=Depends(actor)):
    """Accepts a CSV upload (multipart 'file'), raw text/csv body, or a JSON list of records."""
    ctype = request.headers.get("content-type", "")
    if file is not None:
        text = (await file.read()).decode("utf-8-sig")
        return ingest.ingest_csv_text(entity, text, f"api-upload:{file.filename}:{who['name']}")
    body = await request.body()
    if len(body) > 5_000_000:
        raise HTTPException(413, "payload too large")
    if "json" in ctype:
        recs = json.loads(body)
        if not isinstance(recs, list):
            recs = [recs]
        return ingest.ingest_records(entity, recs, f"api-json:{who['name']}")
    return ingest.ingest_csv_text(entity, body.decode("utf-8-sig"), f"api-csv:{who['name']}")


@app.post("/api/ingest-json/{kind}")
async def ingest_json_api(kind: Literal["pressure_feed_status", "work_order_update"], request: Request, who=Depends(actor)):
    obj = await request.json()
    if kind == "pressure_feed_status":
        return scenarios.apply_pressure_feed_status(obj, f"api:{who['name']}")
    return scenarios.apply_work_order_update(obj, f"api:{who['name']}", actor=who["name"], actor_role=who["role"])


@app.get("/api/ingest/rejects")
def rejects():
    rows = db.query("SELECT * FROM ingest_rejects ORDER BY id DESC LIMIT 200")
    for r in rows:
        r["errors"] = json.loads(r["errors"])
        r["raw"] = json.loads(r["raw"])
    return rows


@app.get("/api/ingest/runs")
def runs():
    return db.query("SELECT * FROM ingest_runs ORDER BY id DESC LIMIT 100")


@app.post("/api/selftest/invalid-ingest")
def invalid_test(_=Depends(admin)):
    return ingest.ingest_csv_file("dma_metrics", DATA_PACK / "samples" / "invalid_ingest.csv", source="samples/invalid_ingest.csv(api)")


# ---------------------------------------------------------------- scenarios / admin
@app.get("/api/scenarios")
def list_scenarios():
    return {"scenarios": scenarios.SCENARIOS, "replayed": db.kv_get("replayed", [])}


@app.post("/api/scenarios/{sid}/replay")
def replay_api(sid: str, _=Depends(admin)):
    if sid.upper() not in scenarios.SCENARIOS:
        raise HTTPException(404, "scenario must be one of A-E")
    out = scenarios.replay(sid)
    live.publish("system", f"Scenario {out['scenario']} replayed: {out['name']}.")
    return out


@app.get("/api/stream")
async def stream(request: Request, after: int = -1, max_events: int = 0,
                 last_event_id: Optional[str] = Header(None)):
    """Server-sent events: every report, reading, case step and rank change as it happens.
    A reconnecting browser sends Last-Event-ID and picks up exactly where it left off."""
    import asyncio
    cursor = int(last_event_id) if (last_event_id or "").isdigit() else after

    async def gen():
        nonlocal cursor
        sent = 0
        if cursor < 0:  # a fresh page gets the recent history first, then live events
            recent = live.last(30)
            for ev in recent:
                yield f"id: {ev['id']}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
            cursor = recent[-1]["id"] if recent else live.head()
        yield ":" + " " * 2048 + "\n\n"  # padding: makes proxies and tunnels flush the stream straight away
        yield f"retry: 2000\nevent: hello\ndata: {json.dumps(live.status())}\n\n"
        idle = 0.0
        while True:
            evs = live.since(cursor)
            for ev in evs:
                cursor = ev["id"]
                sent += 0 if ev.get("quiet") else 1
                yield f"id: {ev['id']}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
            if max_events and sent >= max_events:
                return
            if evs:
                idle = 0.0
            else:
                idle += 0.4
                if idle >= 15:
                    idle = 0.0
                    yield ": keep-alive\n\n"
                    if await request.is_disconnected():
                        return
            await asyncio.sleep(0.4)
    # Bare "text/event-stream" (no charset): some tunnels only stream responses with exactly this type.
    return StreamingResponse(gen(), headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache, no-transform",
                                             "X-Accel-Buffering": "no"})


@app.get("/api/live")
def live_status():
    return live.status() | {"recent": live.last(40)}


@app.post("/api/live/start")
def live_start(speed: float = 1.0, _=Depends(admin)):
    return live.start(speed)


@app.post("/api/live/stop")
def live_stop(_=Depends(admin)):
    live.publish("system", "Live night paused.")
    return live.stop()


@app.post("/api/reset")
def reset_api(_=Depends(admin)):
    live.stop()
    Faults.model_down, Faults.db_down, Faults.roles_down = False, False, set()
    r = scenarios.bootstrap()
    live.clear()
    live.publish("reset", "Demo reset. Everything is back to the starting point: no live data, no crew actions, no replayed scenarios.")
    return {"status": "baseline reloaded", "generated_history_rows": r["generated_history_rows"],
            "invalid_rejected": r["invalid_ingest_test"]["rejected"]}


@app.post("/api/holdout-selftest")
def holdout_api(apply: bool = False, _=Depends(admin)):
    return scenarios.holdout_selftest(apply=apply)


class FaultBody(BaseModel):
    model_down: Optional[bool] = None
    db_down: Optional[bool] = None
    roles_down: Optional[list[Literal["temporal", "hydraulic", "reports", "impact"]]] = None


@app.get("/api/admin/faults")
def get_faults():
    return Faults.as_dict()


@app.post("/api/admin/faults")
def set_faults(body: FaultBody, _=Depends(admin)):
    if body.model_down is not None:
        Faults.model_down = body.model_down
    if body.db_down is not None:
        Faults.db_down = body.db_down
    if body.roles_down is not None:
        Faults.roles_down = set(body.roles_down)
    log_event("resilience", "fault state changed", faults=Faults.as_dict())
    f = Faults.as_dict()
    broken = (["the loss model"] if f["model_down"] else []) + (["the database"] if f["db_down"] else []) + [f"the {r} role" for r in f["roles_down"]]
    live.publish("fault", f"Switched off on purpose: {', '.join(broken)}. Watch the system carry on without it." if broken
                 else "All parts are back on.")
    return f


@app.get("/api/events")
def events(limit: int = 100):
    rows = db.query("SELECT * FROM events ORDER BY id DESC LIMIT ?", (min(limit, 500),))
    for r in rows:
        r["payload"] = json.loads(r["payload"])
    return rows


# ---------------------------------------------------------------- UI
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/field")
def field_view():
    """Phone-first, Bangla-first view for crew leads: assigned jobs, location, and the same audited transitions."""
    return FileResponse(STATIC / "field.html")


WB_COLUMNS = ["dma_id", "dma_name", "zone_code", "basis", "system_input_kl", "billed_metered_kl", "nrw_kl", "nrw_pct",
              "uarl_kl_day", "ili_max", "ili_band", "ili_indicative", "active_event_excess_kl_day",
              "cost_of_waiting_tk_day", "lost_so_far_kl", "priority_rank", "priority_score", "confidence", "action"]


def _water_balance_rows():
    res = pipeline.compute()
    rows = []
    for it in res["items"]:
        e = it.get("economics")
        if not e:
            continue
        b, w, ev = e["balance"], e["iwa"], e["event"]
        rows.append({"dma_id": it["dma_id"], "dma_name": it["dma_name"], "zone_code": it["zone_code"], "basis": b["basis"],
                     "system_input_kl": b["system_input_kl"], "billed_metered_kl": b["billed_metered_kl"], "nrw_kl": b["nrw_kl"],
                     "nrw_pct": b["nrw_pct"], "uarl_kl_day": w["uarl_kl_day"], "ili_max": w["ili_max"], "ili_band": w["band"],
                     "ili_indicative": w["indicative"], "active_event_excess_kl_day": ev["excess_kl_day"],
                     "cost_of_waiting_tk_day": ev["cost_of_waiting_tk_day"], "lost_so_far_kl": ev["lost_so_far_kl"],
                     "priority_rank": it["rank"], "priority_score": it["priority_score"], "confidence": it["confidence"],
                     "action": it["action_label"]})
    return res, rows


@app.get("/api/report/water-balance")
def water_balance_report(format: str = "json"):
    """IWA-style water balance per DMA for utility managers and the regulator. ?format=csv for a spreadsheet."""
    res, rows = _water_balance_rows()
    if format == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=WB_COLUMNS)
        w.writeheader()
        w.writerows(rows)
        name = f"water_balance_{res['as_of'][:10]}.csv"
        return PlainTextResponse(buf.getvalue(), media_type="text/csv",
                                 headers={"Content-Disposition": f'attachment; filename="{name}"'})
    return {"as_of": res["as_of"], "policy_version": res["policy_version"], "city": res.get("city"), "rows": rows,
            "notes": ["NRW = system input - billed metered consumption (IWA water balance), per DMA per day.",
                      "ILI is an upper bound (all NRW treated as real loss) and indicative: Dhaka DMAs sit below the "
                      "UARL formula's calibrated range of 3,000 connections and 25 m pressure.",
                      "Active-event loss and cost of waiting are measured against each DMA's own baseline."]}


LEAK_OUTCOMES = {"leak_repaired", "leak_found_needs_excavation", "leak_confirmed"}
NO_FAULT_OUTCOMES = {"no_fault_found", "false_positive", "meter_or_billing_issue", "billing_artifact_confirmed"}


@app.get("/api/outcomes")
def outcomes():
    """Closed-loop learning signal: what field visits actually found. This is the label a utility would retrain on."""
    rows = [c for c in cases.list_cases() if c.get("resolution")]
    leak = [c for c in rows if c["resolution"] in LEAK_OUTCOMES]
    none = [c for c in rows if c["resolution"] in NO_FAULT_OUTCOMES]
    decided = len(leak) + len(none)
    return {"visits_with_outcome": len(rows), "leak_found": len(leak), "no_leak": len(none),
            "hit_rate": round(len(leak) / decided, 3) if decided else None,
            "recent": [{k: c.get(k) for k in ("case_id", "dma_id", "status", "resolution", "hypothesis", "confidence",
                                                "rank_at_open", "updated_at")} for c in rows[-10:]],
            "note": "Each resolved case is a labelled example (prediction at open vs what the crew found). "
                    "Retraining on these replaces simulated episodes with the utility's own history."}


# ------------------------------------------------------------------ model operations
@app.get("/api/models")
def models_status():
    from . import modelops
    return modelops.status()


@app.post("/api/models/challenger")
def models_train(who=Depends(actor)):
    from . import modelops
    permissions.check(who, "model.train")
    meta = modelops.train_challenger(who["name"], who["role"])
    return {k: meta[k] for k in ("model_version", "trained_on", "evaluation", "gate", "train_seconds")}


@app.post("/api/models/{version}/promote")
def models_promote(version: str, who=Depends(actor)):
    from . import modelops
    permissions.check(who, "model.promote")
    try:
        out = modelops.promote(version, who["name"], who["role"])
    except FileNotFoundError:
        raise HTTPException(404, f"unknown model {version}")
    except modelops.GateError as e:
        raise HTTPException(409, str(e))
    pipeline.invalidate()
    return out


@app.post("/api/models/rollback")
def models_rollback(who=Depends(actor)):
    from . import modelops
    permissions.check(who, "model.rollback")
    out = modelops.rollback(who["name"], who["role"])
    pipeline.invalidate()
    return out
