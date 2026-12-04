"""Live activity: an event bus the browser listens to, and a scripted "live night" that feeds real records through
the normal ingest pipeline one at a time.

Everything that changes the picture lands on the bus: each citizen report as it arrives, meter readings, a sensor going
quiet, a person moving a case, and the ranking shifting as a result. The browser subscribes over server-sent events
(/api/stream) and redraws as soon as something lands, instead of waiting for its next poll."""
import csv
import io
import json
import threading
import time

from . import db
from .config import DATA_PACK
from .logging_setup import log_warn
from .util import iso, utcnow

SCEN = DATA_PACK / "scenarios"
_lock = threading.Lock()
_events = []          # [(seq, event)]
_seq = 0
_MAX = 400
_state = {"running": False, "step": 0, "total": 0, "stop": None, "thread": None}
_watch = {"version": None, "ranks": None, "thread": None}


# ------------------------------------------------------------------ bus
def publish(kind, text, **extra):
    global _seq
    with _lock:
        _seq += 1
        ev = {"id": _seq, "ts": iso(utcnow()), "kind": kind, "text": text, **extra}
        _events.append((_seq, ev))
        del _events[:-_MAX]
    return ev


def since(after):
    with _lock:
        return [e for s, e in _events if s > after]


def head():
    with _lock:
        return _seq


def last(n=40):
    with _lock:
        return [e for _, e in _events[-n:]]


def clear():
    with _lock:
        _events.clear()
    _watch["ranks"] = None


def status():
    return {"running": _state["running"], "step": _state["step"], "total": _state["total"]}


# ------------------------------------------------------------------ ranking watcher: turns any data change into plain events
def _rank_map(res):
    return {it["dma_id"]: (it["rank"], round(it["priority_score"]), it["dma_name"], it["confidence_band"]) for it in res["items"]}


def _check_once():
    from . import pipeline
    v = db.kv_get("data_version", 0)
    if v == _watch["version"]:
        return
    _watch["version"] = v
    res = pipeline.compute()
    now = _rank_map(res)
    before = _watch["ranks"]
    _watch["ranks"] = now
    if before:
        moved = []
        for dma, (rank, score, name, band) in now.items():
            b = before.get(dma)
            if not b:
                continue
            d = abs(b[1] - score)
            # news = a district's own evidence moved it: a new place in the list, or a big jump in place.
            # Neighbours shuffling because someone else moved is not news for the control room.
            if (b[0] != rank and d >= 3) or d >= 8:
                moved.append((rank, dma, name, b, score, band))
        for rank, dma, name, b, score, band in sorted(moved)[:4]:
            if b[0] > rank:
                txt = f"{name} moved up from #{b[0]} to #{rank} (priority {b[1]} → {score})."
            elif b[0] < rank:
                txt = f"{name} moved down from #{b[0]} to #{rank} (priority {b[1]} → {score})."
            else:
                txt = f"{name} priority {'rose' if score > b[1] else 'fell'} from {b[1]} to {score}."
            if b[3] != band:
                txt += f" The system is now {'more' if band == 'high' or (band == 'medium' and b[3] == 'low') else 'less'} sure."
            publish("rank", txt, dma_id=dma)
    publish("version", "", data_version=v, quiet=True)


def _watch_loop():
    while True:
        try:
            _check_once()
        except Exception as e:  # never let the watcher die
            log_warn("live", "watcher error", error=str(e))
        time.sleep(0.6)


def start_watcher():
    if _watch["thread"] is None:
        t = threading.Thread(target=_watch_loop, name="live-watcher", daemon=True)
        _watch["thread"] = t
        t.start()


# ------------------------------------------------------------------ the scripted live night
def _csv_rows(path):
    text = path.read_text(encoding="utf-8")
    rows = list(csv.DictReader(io.StringIO(text)))
    header = text.splitlines()[0]
    return header, rows


def _row_text(header, row):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=header.split(","), lineterminator="\n")
    w.writeheader()
    w.writerow(row)
    return buf.getvalue()


CHANNEL = {"social": "a social media post", "app": "the WASA app", "call_center": "the call centre", "sms": "SMS", "whatsapp": "WhatsApp"}
LANG = {"bn": "Bangla", "en": "English", "banglish": "Banglish", "mixed": "mixed Bangla and English"}


def _after_report(rid):
    from . import pipeline
    res = pipeline.compute()
    a = next((x for x in res["reports_annotated"] if x["report_id"] == rid), None)
    names = {it["dma_id"]: it["dma_name"] for it in res["items"]}
    if not a:
        return None, "could not be placed yet"
    where = names.get(a.get("dma_id"), "no district yet, held for a person")
    tail = f"same complaint as {a['dup_of'].upper()}, counted once" if a.get("dup_of") else "a new person"
    lang = LANG.get(a.get("language_detected") or a.get("language"), a.get("language_detected") or "")
    sym = ", ".join(s.replace("_", " ") for s in (a.get("symptoms") or [])) or "no symptom found"
    return a.get("dma_id"), f"→ {where}. Read as {lang}: {sym}. {tail.capitalize()}."


def _gist(dma_id):
    from . import inbox, pipeline
    it = next((x for x in pipeline.compute()["items"] if x["dma_id"] == dma_id), None)
    return (it["dma_name"], inbox.gist(it)) if it else (dma_id, "")


def _steps():
    from . import ingest, scenarios
    steps = [("system", "Live night started. New data will land here as it arrives.", None, None)]
    header, rows = _csv_rows(SCEN / "scenario_b_report_flood" / "citizen_reports_burst.csv")
    for r in rows:
        def go(r=r):
            ingest.ingest_csv_text("citizen_reports", _row_text(header, r), source="live")
            dma, tail = _after_report(r["report_id"])
            return dma, f"New complaint from {CHANNEL.get(r['channel'], r['channel'])}: \"{r['text']}\" {tail}"
        steps.append(("report", None, go, 2.2))

    def b_meters():
        ingest.ingest_csv_file("dma_metrics", SCEN / "scenario_b_report_flood" / "dma_metrics_overlay.csv", source="live")
        name, g = _gist("DMA-DHN-003")
        return "DMA-DHN-003", f"New meter readings from {name}: flow looks normal. {g}"
    steps.append(("meter", None, b_meters, 3.5))

    def a_billing():
        ingest.ingest_csv_file("dma_metrics", SCEN / "scenario_a_billing_spike" / "dma_metrics_overlay.csv", source="live")
        name, g = _gist("DMA-JTR-002")
        return "DMA-JTR-002", f"New billing batch for {name}: billed use jumped. {g}"
    steps.append(("meter", None, a_billing, 4))

    def c_sensors():
        obj = json.loads((SCEN / "scenario_c_stale_pressure" / "pressure_feed_status.json").read_text())
        scenarios.apply_pressure_feed_status(obj, "live")
        return "DMA-MDP-007", "Pressure sensors in Mohammadpur Beribadh and Mirpur-10 went quiet. Their ranks are held and confidence is lowered until readings return."
    steps.append(("sensor", None, c_sensors, 4))
    return steps


def _run(stop, speed):
    steps = _steps()
    _state.update(total=len(steps), step=0)
    try:
        for i, (kind, text, fn, delay) in enumerate(steps, 1):
            if stop.wait((delay or 0.3) / speed):
                break
            _state["step"] = i
            try:
                dma, msg = fn() if fn else (None, text)
            except Exception as e:
                log_warn("live", "step failed", step=i, error=str(e))
                publish("system", f"A live update could not be loaded: {e}")
                continue
            publish(kind, msg, dma_id=dma, step=i, total=len(steps))
        else:
            publish("system", "Live night finished. Press Reset demo to start again from the beginning.")
    finally:
        _state.update(running=False, stop=None, thread=None)
        publish("live", "", running=False, quiet=True)


def start(speed=1.0):
    if _state["running"]:
        return status()
    stop = threading.Event()
    _state.update(running=True, stop=stop, step=0)
    publish("live", "", running=True, quiet=True)
    t = threading.Thread(target=_run, args=(stop, max(0.2, min(speed, 10.0))), name="live-night", daemon=True)
    _state["thread"] = t
    t.start()
    return status()


def stop(wait=True):
    ev, t = _state.get("stop"), _state.get("thread")
    if ev:
        ev.set()
    if wait and t:
        t.join(timeout=10)
    return status()


def case_event(conn, case_id, action, actor, actor_role, from_status, to_status, details):
    """Called from the audit trail, so every human step on a case shows up live."""
    try:
        row = conn.execute("SELECT c.dma_id, m.name FROM cases c LEFT JOIN dma_master m ON m.dma_id=c.dma_id WHERE case_id=?",
                           (case_id,)).fetchone()
        name = row["name"] if row else case_id
        words = {"assigned": "sent a crew to", "acknowledged": "accepted the job at", "in_progress": "started work at",
                 "resolved": "finished work at", "escalated": "asked for help at", "false_positive": "marked not a leak:",
                 "closed": "closed the case for"}
        if action == "created":
            text = f"{actor} opened a case for {name}."
        else:
            text = f"{actor} {words.get(to_status, 'updated')} {name}."
        res = (details or {}).get("resolution")
        if res and to_status in ("resolved", "escalated", "false_positive"):
            text += f" Result: {res.replace('_', ' ')}."
        publish("case", text, dma_id=row["dma_id"] if row else None, case_id=case_id, actor_role=actor_role)
    except Exception as e:
        log_warn("live", "case event failed", error=str(e))
