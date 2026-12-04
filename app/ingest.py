"""Schema-driven ingest. Every row is checked against the Data_Pack JSON schema plus semantic checks
(known DMA, strict UTC timestamps). Rejected rows are stored in ingest_rejects and logged. Nothing is silently dropped."""
import csv
import io
import json
from pathlib import Path

from jsonschema import Draft202012Validator

from . import db
from .config import DATA_PACK
from .logging_setup import log_event, log_warn
from .metrics_prom import INGEST_ROWS
from .util import iso, parse_ts, redact, utcnow

SCHEMA_DIR = DATA_PACK / "schemas"
ENTITY_SCHEMA = {
    "dma_master": "dma_master", "dma_metrics": "dma_metrics", "citizen_reports": "citizen_reports",
    "work_orders": "work_orders", "pressure_events": "pressure_events", "critical_sites": "critical_sites",
    "crews": "crews", "landmark_gazetteer": "landmark_gazetteer",
    "pressure_feed_status": "pressure_feed_status", "work_order_update": "work_order_update",
}
DMA_FK = {"dma_metrics": "dma_id", "work_orders": "dma_id", "pressure_events": "dma_id",
          "critical_sites": "dma_id", "landmark_gazetteer": "dma_id"}
_schemas = {}


def schema(entity):
    if entity not in _schemas:
        with open(SCHEMA_DIR / f"{ENTITY_SCHEMA[entity]}.schema.json", encoding="utf-8") as f:
            s = json.load(f)
        _schemas[entity] = (s, Draft202012Validator(s))
    return _schemas[entity]


def _types(prop):
    t = prop.get("type")
    if t is None and "enum" in prop:
        return ["string"]
    return t if isinstance(t, list) else [t]


def coerce_csv_row(entity, row):
    """Turn CSV strings into typed values according to the schema. Coercion errors are returned rather than raised."""
    s, _ = schema(entity)
    props = s.get("properties", {})
    out, errors = {}, []
    for key, raw in row.items():
        if key is None:
            errors.append("row has more columns than header")
            continue
        val = raw.strip() if isinstance(raw, str) else raw
        prop = props.get(key)
        if prop is None:  # extra column (e.g. notes_for_team_validation): keep as-is
            out[key] = val if val != "" else None
            continue
        types = _types(prop)
        nullable = "null" in types
        if val in ("", None) or (val == "null" and nullable):
            # quirk: work_orders writes missing assignee_role as literal "null"
            if prop.get("type") == "array":
                out[key] = []
            elif nullable or key not in s.get("required", []):
                out[key] = None
            else:
                out[key] = None  # left to required-check below
            continue
        if "array" in types:
            out[key] = [t.strip() for t in val.split("|") if t.strip()]
        elif "number" in types:
            try:
                out[key] = float(val)
            except ValueError:
                errors.append(f"{key}: not a number ({val!r})")
                out[key] = val
        elif "integer" in types:
            try:
                out[key] = int(float(val))
            except ValueError:
                errors.append(f"{key}: not an integer ({val!r})")
                out[key] = val
        else:
            out[key] = val
    # drop None for non-nullable optional fields so jsonschema does not complain about type
    for key in list(out):
        prop = props.get(key)
        if prop and out[key] is None and "null" not in _types(prop):
            if key in s.get("required", []):
                errors.append(f"{key}: required value missing")
            out.pop(key)
    return out, errors


def validate_record(entity, rec, known_dmas):
    s, validator = schema(entity)
    errors = [f"{'/'.join(str(p) for p in e.path) or '(root)'}: {e.message}" for e in validator.iter_errors(rec)]
    for key, prop in s.get("properties", {}).items():
        if prop.get("format") == "date-time" and rec.get(key) not in (None, ""):
            try:
                parse_ts(rec[key])
            except (ValueError, TypeError):
                errors.append(f"{key}: invalid timestamp ({rec.get(key)!r})")
    fk = DMA_FK.get(entity)
    if fk and rec.get(fk) and known_dmas is not None and rec[fk] not in known_dmas:
        errors.append(f"{fk}: unknown DMA {rec[fk]!r} (not in dma_master)")
    if entity == "dma_metrics" and not errors:
        inflow = rec.get("inflow_kl")
        if inflow and rec["night_flow_kl_h"] >= inflow / 24:
            errors.append("night_flow_kl_h must stay below average hourly inflow (inflow_kl/24)")
    return sorted(set(errors))


def known_dma_ids():
    return {r["dma_id"] for r in db.query("SELECT dma_id FROM dma_master")}


def _reject(conn, source, entity, row_num, raw, errors):
    conn.execute("INSERT INTO ingest_rejects(ts,source,entity,row_num,raw,errors) VALUES(?,?,?,?,?,?)",
                 (iso(utcnow()), source, entity, row_num, json.dumps(raw, ensure_ascii=False, default=str), json.dumps(errors)))
    INGEST_ROWS.labels(entity=entity, outcome="rejected").inc()
    log_warn("ingest", "row rejected", entity=entity, source=source, row=row_num, errors=errors)


def _insert(conn, entity, rec, source):
    now = iso(utcnow())
    if entity == "dma_master":
        conn.execute("INSERT OR REPLACE INTO dma_master VALUES(?,?,?,?,?,?,?,?)",
                     (rec["dma_id"], rec["name"], rec["zone_code"], rec["centroid_lat"], rec["centroid_lon"],
                      rec.get("population_est"), rec.get("pipe_km_est"), rec.get("parent_dma_id")))
    elif entity == "dma_metrics":
        ts = iso(parse_ts(rec["ts"]))
        conn.execute("""INSERT INTO dma_metrics(dma_id,ts,metered_consumption_kl,night_flow_kl_h,inflow_kl,
                        data_quality_flags,ground_truth_tag,source,observed_ts,ingested_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                     (rec["dma_id"], ts, rec["metered_consumption_kl"], rec["night_flow_kl_h"], rec.get("inflow_kl"),
                      json.dumps(rec.get("data_quality_flags") or ["ok"]), rec.get("ground_truth_tag"), source,
                      rec.get("observed_ts") or ts, now))
    elif entity == "citizen_reports":
        conn.execute("INSERT OR REPLACE INTO citizen_reports VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                     (rec["report_id"], iso(parse_ts(rec["ts"])), rec["channel"], redact(rec["text"]), rec["language"],  # phone/email never stored
                      rec.get("landmark"), rec.get("dma_id_hint"), rec.get("lat"), rec.get("lon"),
                      rec.get("duplicate_of"), source, now))
    elif entity == "work_orders":
        conn.execute("INSERT OR REPLACE INTO work_orders VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (rec["wo_id"], rec["dma_id"], iso(parse_ts(rec["opened_at"])), rec["type"], rec["status"],
                      rec.get("priority_hint"), rec.get("sla_hours_remaining"), rec.get("assignee_role"),
                      rec.get("closed_at"), rec.get("resolution_code"), rec.get("notes"), source, now))
    elif entity == "pressure_events":
        conn.execute("INSERT OR REPLACE INTO pressure_events VALUES(?,?,?,?,?,?,?,?,?)",
                     (rec["event_id"], rec["dma_id"], iso(parse_ts(rec["ts_start"])),
                      iso(parse_ts(rec["ts_end"])) if rec.get("ts_end") else None, rec["severity"],
                      rec["pressure_kpa"], rec.get("sensor_id"), rec.get("feed_status", "live"), source))
        if rec.get("sensor_id"):
            conn.execute("""INSERT INTO sensor_status(sensor_id,dma_id,feed_status,last_live_at,updated_at,source)
                            VALUES(?,?,?,?,?,?) ON CONFLICT(sensor_id) DO NOTHING""",
                         (rec["sensor_id"], rec["dma_id"], rec.get("feed_status", "live"), None, now, source))
    elif entity == "critical_sites":
        conn.execute("INSERT OR REPLACE INTO critical_sites VALUES(?,?,?,?,?,?)",
                     (rec["site_id"], rec["name"], rec["site_type"], rec["dma_id"], rec["lat"], rec["lon"]))
    elif entity == "crews":
        conn.execute("INSERT OR REPLACE INTO crews VALUES(?,?,?,?,?,?,?,?,?,?)",
                     (rec["crew_id"], rec["crew_name"], rec["crew_type"], rec.get("assignee_role"), rec["shift"],
                      iso(parse_ts(rec["shift_start"])), iso(parse_ts(rec["shift_end"])), rec["status"],
                      rec.get("base_zone_code"), rec.get("max_jobs_per_shift", 1)))
    elif entity == "landmark_gazetteer":
        conn.execute("INSERT OR REPLACE INTO landmarks VALUES(?,?,?,?,?,?)",
                     (rec["landmark_id"], rec["landmark"], rec["aliases"], rec["dma_id"], rec["lat"], rec["lon"]))


def ingest_records(entity, records, source, raw_rows=None, coercion_errors=None):
    """Validate and store a list of records. Returns a summary with accepted/rejected counts and reasons."""
    if entity not in ENTITY_SCHEMA:
        raise ValueError(f"unknown entity {entity}")
    known = known_dma_ids() if entity != "dma_master" else None
    accepted, rejected, reasons = 0, 0, []
    with db.tx() as conn:
        for i, rec in enumerate(records):
            errs = list((coercion_errors or [[]] * len(records))[i]) + validate_record(entity, rec, known)
            # citizen reports: an unknown dma_id_hint is not fatal; it is cleared and re-resolved by the NLP role
            if entity == "citizen_reports" and rec.get("dma_id_hint") and known and rec["dma_id_hint"] not in known:
                rec["dma_id_hint"] = None
            if errs:
                rejected += 1
                reasons.append({"row": i + 2, "errors": errs})  # +2 = header + 1-based
                _reject(conn, source, entity, i + 2, (raw_rows or records)[i], errs)
                continue
            _insert(conn, entity, rec, source)
            accepted += 1
            INGEST_ROWS.labels(entity=entity, outcome="accepted").inc()
            if entity == "dma_master":
                known = None
        conn.execute("INSERT INTO ingest_runs(ts,source,entity,accepted,rejected) VALUES(?,?,?,?,?)",
                     (iso(utcnow()), source, entity, accepted, rejected))
        if accepted:
            db.bump_data_version(conn)
    log_event("ingest", "ingest run", entity=entity, source=source, accepted=accepted, rejected=rejected)
    return {"entity": entity, "source": source, "accepted": accepted, "rejected": rejected, "rejections": reasons}


def ingest_csv_text(entity, text, source):
    reader = csv.DictReader(io.StringIO(text))
    raw_rows, records, cerrs = [], [], []
    for row in reader:
        raw_rows.append(dict(row))
        rec, errs = coerce_csv_row(entity, row)
        records.append(rec)
        cerrs.append(errs)
    return ingest_records(entity, records, source, raw_rows=raw_rows, coercion_errors=cerrs)


def ingest_csv_file(entity, path, source=None):
    path = Path(path)
    return ingest_csv_text(entity, path.read_text(encoding="utf-8-sig"), source or path.name)


BASELINE_FILES = [
    ("dma_master", "dma_master.csv"), ("landmark_gazetteer", "landmark_gazetteer.csv"),
    ("critical_sites", "critical_sites.csv"), ("crews", "crews.csv"), ("dma_metrics", "dma_metrics.csv"),
    ("citizen_reports", "citizen_reports.csv"), ("work_orders", "work_orders.csv"),
    ("pressure_events", "pressure_events.csv"),
]


def load_baseline():
    results = []
    for entity, fname in BASELINE_FILES:
        results.append(ingest_csv_file(entity, DATA_PACK / "samples" / fname, source=f"starter:{fname}"))
    return results


def guess_entity(header):
    cols = set(header)
    if {"metered_consumption_kl", "night_flow_kl_h"} <= cols:
        return "dma_metrics"
    if {"report_id", "text"} <= cols:
        return "citizen_reports"
    if {"wo_id", "opened_at"} <= cols:
        return "work_orders"
    if {"event_id", "pressure_kpa"} <= cols:
        return "pressure_events"
    if {"crew_id", "shift"} <= cols:
        return "crews"
    if {"site_id", "site_type"} <= cols:
        return "critical_sites"
    if {"landmark_id", "aliases"} <= cols:
        return "landmark_gazetteer"
    if {"dma_id", "zone_code"} <= cols:
        return "dma_master"
    return None
