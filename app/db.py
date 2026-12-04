"""SQLite storage layer: schema, connections, retry, and a fault-injection hook for the resilience demo."""
import json
import sqlite3
import threading
import time
from contextlib import contextmanager

from .config import DB_PATH
from .util import iso, utcnow

_write_lock = threading.RLock()


class DBUnavailable(Exception):
    pass


class Faults:
    """Process-wide fault switches, set from the admin API, used to demonstrate degraded behaviour."""
    model_down = False
    db_down = False
    roles_down: set = set()

    @classmethod
    def as_dict(cls):
        return {"model_down": cls.model_down, "db_down": cls.db_down, "roles_down": sorted(cls.roles_down)}


SCHEMA = """
CREATE TABLE IF NOT EXISTS dma_master(
  dma_id TEXT PRIMARY KEY, name TEXT, zone_code TEXT, centroid_lat REAL, centroid_lon REAL,
  population_est INTEGER, pipe_km_est REAL, parent_dma_id TEXT);
CREATE TABLE IF NOT EXISTS dma_metrics(
  id INTEGER PRIMARY KEY AUTOINCREMENT, dma_id TEXT, ts TEXT, metered_consumption_kl REAL,
  night_flow_kl_h REAL, inflow_kl REAL, data_quality_flags TEXT, ground_truth_tag TEXT,
  source TEXT, observed_ts TEXT, ingested_at TEXT);
CREATE INDEX IF NOT EXISTS ix_metrics_dma_ts ON dma_metrics(dma_id, ts);
CREATE TABLE IF NOT EXISTS citizen_reports(
  report_id TEXT PRIMARY KEY, ts TEXT, channel TEXT, text TEXT, language TEXT, landmark TEXT,
  dma_id_hint TEXT, lat REAL, lon REAL, duplicate_of TEXT, source TEXT, ingested_at TEXT);
CREATE TABLE IF NOT EXISTS work_orders(
  wo_id TEXT PRIMARY KEY, dma_id TEXT, opened_at TEXT, type TEXT, status TEXT, priority_hint TEXT,
  sla_hours_remaining REAL, assignee_role TEXT, closed_at TEXT, resolution_code TEXT, notes TEXT,
  source TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS pressure_events(
  event_id TEXT PRIMARY KEY, dma_id TEXT, ts_start TEXT, ts_end TEXT, severity TEXT,
  pressure_kpa REAL, sensor_id TEXT, feed_status TEXT, source TEXT);
CREATE TABLE IF NOT EXISTS critical_sites(
  site_id TEXT PRIMARY KEY, name TEXT, site_type TEXT, dma_id TEXT, lat REAL, lon REAL);
CREATE TABLE IF NOT EXISTS crews(
  crew_id TEXT PRIMARY KEY, crew_name TEXT, crew_type TEXT, assignee_role TEXT, shift TEXT,
  shift_start TEXT, shift_end TEXT, status TEXT, base_zone_code TEXT, max_jobs_per_shift INTEGER);
CREATE TABLE IF NOT EXISTS landmarks(
  landmark_id TEXT PRIMARY KEY, landmark TEXT, aliases TEXT, dma_id TEXT, lat REAL, lon REAL);
CREATE TABLE IF NOT EXISTS sensor_status(
  sensor_id TEXT PRIMARY KEY, dma_id TEXT, feed_status TEXT, last_live_at TEXT, updated_at TEXT, source TEXT);
CREATE TABLE IF NOT EXISTS dma_flag_overlay(
  id INTEGER PRIMARY KEY AUTOINCREMENT, dma_id TEXT, ts TEXT, flags TEXT, source TEXT);
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS prediction_log(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, as_of TEXT, data_version INTEGER,
  dma_id TEXT, model_version TEXT, p_loss REAL, score REAL, confidence REAL, rank INTEGER, features TEXT, ood TEXT);
CREATE TABLE IF NOT EXISTS cases(
  case_id TEXT PRIMARY KEY, dma_id TEXT, title TEXT, status TEXT, owner TEXT, assigned_to TEXT,
  sent_to TEXT, next_step TEXT, priority_score REAL, rank_at_open INTEGER, wo_id TEXT,
  hypothesis TEXT, confidence REAL, created_at TEXT, updated_at TEXT, resolution TEXT);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, sim_ts TEXT, entity_type TEXT, entity_id TEXT,
  action TEXT, actor TEXT, actor_role TEXT, from_status TEXT, to_status TEXT, details TEXT);
CREATE TABLE IF NOT EXISTS ingest_rejects(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, source TEXT, entity TEXT, row_num INTEGER,
  raw TEXT, errors TEXT);
CREATE TABLE IF NOT EXISTS ingest_runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, source TEXT, entity TEXT, accepted INTEGER,
  rejected INTEGER, generated INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, kind TEXT, payload TEXT);
"""


def _connect():
    conn = sqlite3.connect(DB_PATH, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


_local = threading.local()


def get_conn():
    if Faults.db_down:
        raise DBUnavailable("database unavailable (fault injected)")
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = _connect()
        _local.conn = conn
    return conn


def with_retry(fn, attempts=3, base_delay=0.05):
    last = None
    for i in range(attempts):
        try:
            return fn()
        except sqlite3.OperationalError as e:  # e.g. "database is locked"
            last = e
            time.sleep(base_delay * (2 ** i))
    raise DBUnavailable(str(last))


def query(sql, params=()):
    return with_retry(lambda: [dict(r) for r in get_conn().execute(sql, params).fetchall()])


def query_one(sql, params=()):
    rows = query(sql, params)
    return rows[0] if rows else None


@contextmanager
def tx():
    conn = get_conn()
    with _write_lock:
        try:
            conn.execute("BEGIN")
            yield conn
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise


def init_schema(reset=False):
    conn = _connect()
    if reset:
        for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
            conn.execute(f"DROP TABLE IF EXISTS {name}")
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()


def kv_get(key, default=None):
    row = query_one("SELECT value FROM kv WHERE key=?", (key,))
    return json.loads(row["value"]) if row else default


def kv_set(key, value, conn=None):
    sql = "INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value"
    if conn is not None:
        conn.execute(sql, (key, json.dumps(value)))
    else:
        with tx() as c:
            c.execute(sql, (key, json.dumps(value)))


def bump_data_version(conn=None):
    v = (kv_get("data_version", 0) or 0) + 1
    kv_set("data_version", v, conn)
    return v


def add_event(kind, payload, conn=None):
    sql = "INSERT INTO events(ts,kind,payload) VALUES(?,?,?)"
    args = (iso(utcnow()), kind, json.dumps(payload, ensure_ascii=False, default=str))
    if conn is not None:
        conn.execute(sql, args)
    else:
        with tx() as c:
            c.execute(sql, args)
