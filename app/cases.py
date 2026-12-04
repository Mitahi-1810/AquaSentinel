"""Human-owned case workflow with a full audit trail.

States: new → assigned → acknowledged → in_progress → resolved → closed, plus escalated and false_positive.
Every transition is validated against the state machine and written to audit_log (actor, role, from/to, details).
Assigning a review_required item needs an explicit confirm_review from a human, so there is no auto-dispatch."""
import json

from . import db
from .logging_setup import log_event
from .metrics_prom import CASE_TRANSITIONS
from .util import iso, utcnow

TRANSITIONS = {
    "new": {"assigned", "escalated", "false_positive"},
    "assigned": {"assigned", "acknowledged", "escalated"},
    "acknowledged": {"in_progress", "escalated"},
    "in_progress": {"resolved", "escalated"},
    "escalated": {"assigned", "in_progress", "resolved"},
    "resolved": {"closed", "in_progress"},
    "false_positive": {"closed"},
    "closed": set(),
}
WO_TO_CASE = {"open": "new", "assigned": "assigned", "in_progress": "in_progress", "escalated": "escalated", "closed": "closed"}


class CaseError(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


def audit(conn, entity_type, entity_id, action, actor, actor_role, from_status=None, to_status=None, details=None, sim_ts=None):
    conn.execute("""INSERT INTO audit_log(ts,sim_ts,entity_type,entity_id,action,actor,actor_role,from_status,to_status,details)
                    VALUES(?,?,?,?,?,?,?,?,?,?)""",
                 (iso(utcnow()), sim_ts, entity_type, entity_id, action, actor, actor_role, from_status, to_status,
                  json.dumps(details or {}, ensure_ascii=False)))
    log_event("case", "audit", entity_type=entity_type, entity_id=entity_id, action=action, actor=actor,
              actor_role=actor_role, from_status=from_status, to_status=to_status)
    if entity_type == "case":
        from . import live
        live.case_event(conn, entity_id, action, actor, actor_role, from_status, to_status, details)


def _next_id(conn):
    n = conn.execute("SELECT COUNT(*) FROM cases").fetchone()[0] + 1
    return f"CASE-{n:04d}"


def create_case(dma_id, actor, actor_role, item=None, wo_id=None, title=None, sim_ts=None, conn=None):
    def _do(c):
        existing = c.execute("SELECT case_id FROM cases WHERE dma_id=? AND status NOT IN ('closed') AND (wo_id IS ? OR ? IS NULL)",
                             (dma_id, wo_id, wo_id)).fetchone()
        if existing and item is not None:
            raise CaseError(f"open case {existing[0]} already exists for {dma_id}", 409)
        cid = _next_id(c)
        now = iso(utcnow())
        c.execute("""INSERT INTO cases(case_id,dma_id,title,status,owner,assigned_to,sent_to,next_step,priority_score,
                     rank_at_open,wo_id,hypothesis,confidence,created_at,updated_at,resolution) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (cid, dma_id, title or (f"{dma_id}: {item['action_label']}" if item else dma_id), "new", None, None, None,
                   item["action_label"] if item else None, item["priority_score"] if item else None,
                   item["rank"] if item else None, wo_id, ",".join(item["hypotheses"]) if item else None,
                   item["confidence"] if item else None, now, now, None))
        audit(c, "case", cid, "created", actor, actor_role, None, "new",
              {"from_queue": bool(item), "rank": item["rank"] if item else None, "score": item["priority_score"] if item else None,
               "confidence": item["confidence"] if item else None, "review_required": item["review_required"] if item else None,
               "wo_id": wo_id}, sim_ts)
        return cid
    if conn is not None:
        return _do(conn)
    with db.tx() as c:
        cid = _do(c)
        db.bump_data_version(c)
    return cid


def transition(case_id, to_status, actor, actor_role, owner=None, assigned_to=None, sent_to=None, next_step=None,
               note=None, confirm_review=False, review_required=False, sim_ts=None, conn=None, resolution=None):
    def _do(c):
        row = c.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
        if not row:
            raise CaseError(f"case {case_id} not found", 404)
        cur = row["status"]
        if to_status not in TRANSITIONS.get(cur, set()):
            raise CaseError(f"illegal transition {cur} → {to_status}; allowed: {sorted(TRANSITIONS.get(cur, []))}", 409)
        if to_status == "assigned":
            if not assigned_to:
                raise CaseError("assigned_to (crew or person) is required to assign")
            if review_required and not confirm_review:
                raise CaseError("this item is review_required: a human must confirm they reviewed the evidence (confirm_review=true)", 428)
        new_owner = owner or row["owner"] or (actor if to_status == "assigned" else None)
        c.execute("""UPDATE cases SET status=?, owner=?, assigned_to=COALESCE(?,assigned_to), sent_to=COALESCE(?,sent_to),
                     next_step=COALESCE(?,next_step), updated_at=?, resolution=COALESCE(?,resolution) WHERE case_id=?""",
                  (to_status, new_owner, assigned_to, sent_to, next_step, iso(utcnow()), resolution, case_id))
        audit(c, "case", case_id, "transition", actor, actor_role, cur, to_status,
              {"owner": new_owner, "assigned_to": assigned_to, "sent_to": sent_to, "next_step": next_step, "note": note,
               "confirm_review": confirm_review, "resolution": resolution}, sim_ts)
        CASE_TRANSITIONS.labels(to_status=to_status).inc()
        return cur
    if conn is not None:
        return _do(conn)
    with db.tx() as c:
        prev = _do(c)
        db.bump_data_version(c)
    return prev


DONE = ("resolved", "false_positive", "closed")


def handled():
    """Districts whose latest case was finished after their newest readings arrived. They leave the active queue
    until new data comes in; then they are judged again on the fresh readings."""
    rows = db.query("""SELECT c.* FROM cases c
        JOIN (SELECT dma_id, MAX(updated_at) u FROM cases GROUP BY dma_id) l ON l.dma_id=c.dma_id AND l.u=c.updated_at
        WHERE c.status IN ('resolved','false_positive','closed')
          AND c.updated_at >= COALESCE((SELECT MAX(ingested_at) FROM dma_metrics m WHERE m.dma_id=c.dma_id), '')""")
    return {r["dma_id"]: {"case_id": r["case_id"], "status": r["status"], "resolution": r["resolution"], "at": r["updated_at"]}
            for r in rows}


def list_cases():
    return db.query("SELECT * FROM cases ORDER BY CASE status WHEN 'closed' THEN 1 ELSE 0 END, COALESCE(priority_score,0) DESC, case_id")


def case_audit(case_id):
    rows = db.query("SELECT * FROM audit_log WHERE entity_id=? OR (entity_type='work_order' AND entity_id=(SELECT wo_id FROM cases WHERE case_id=?)) ORDER BY id", (case_id, case_id))
    for r in rows:
        r["details"] = json.loads(r["details"] or "{}")
    return rows


def seed_from_work_orders(sim_ts=None):
    with db.tx() as c:
        for wo in c.execute("SELECT * FROM work_orders WHERE status!='closed' ORDER BY opened_at").fetchall():
            cid = create_case(wo["dma_id"], "system:ingest", "system", wo_id=wo["wo_id"],
                              title=f"{wo['wo_id']} {wo['type']} ({wo['dma_id']})", sim_ts=sim_ts, conn=c)
            st = WO_TO_CASE.get(wo["status"], "new")
            if st != "new":
                c.execute("UPDATE cases SET status=?, sent_to=?, assigned_to=?, owner=? WHERE case_id=?",
                          (st, wo["assignee_role"], wo["assignee_role"], "zone_engineer" if wo["assignee_role"] else None, cid))
                audit(c, "case", cid, "imported_status", "system:ingest", "system", "new", st,
                      {"wo_status": wo["status"], "assignee_role": wo["assignee_role"]}, sim_ts)
            elif wo["assignee_role"]:
                c.execute("UPDATE cases SET sent_to=? WHERE case_id=?", (wo["assignee_role"], cid))
        db.bump_data_version(c)
