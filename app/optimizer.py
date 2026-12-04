"""Crew-constrained dispatch proposal (optimization role).

A small integer program (scipy.optimize.milp) chooses which ranked items the *available* crews should take:
  maximise   Σ priority_i × match(i,c) × x_ic  − zone_penalty
  subject to Σ_c x_ic ≤ 1 (an item gets at most one crew), Σ_i x_ic ≤ max_jobs_per_shift(c), x_ic ∈ {0,1}
Match is 1.0 for the exact crew type, 0.7 when an acoustic crew can do a field pressure check, otherwise 0.
The result is only a PROPOSAL. Every assignment needs coordinator approval; nothing is dispatched automatically.
"""
import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

from .util import parse_ts

COMPAT = {("pressure_survey", "acoustic_survey"): 0.7, ("acoustic_survey", "pressure_survey"): 0.5}


def crews_available(crews, as_of):
    out = []
    for c in crews:
        on_shift = parse_ts(c["shift_start"]) <= as_of <= parse_ts(c["shift_end"])
        out.append({**c, "on_shift": on_shift, "usable": on_shift and c["status"] == "available"})
    return out


def propose(queue, crews, as_of):
    cs = crews_available(crews, as_of)
    usable = [c for c in cs if c["usable"]]
    items = [q for q in queue if q["crew_type"]]
    desk = [{"dma_id": q["dma_id"], "rank": q["rank"], "action": q["action_label"], "assignee": "NRW analyst (desk)"}
            for q in queue if not q["crew_type"] and q["action"] != "monitor"]
    if not items or not usable:
        return {"assignments": [], "deferred": [{"dma_id": q["dma_id"], "rank": q["rank"], "reason": "no crew available on shift"} for q in items],
                "desk_reviews": desk, "crews": cs, "solver": "none", "objective": 0}
    n, m = len(items), len(usable)
    match = np.zeros((n, m))
    for a, q in enumerate(items):
        for b, c in enumerate(usable):
            mt = 1.0 if c["crew_type"] == q["crew_type"] else COMPAT.get((q["crew_type"], c["crew_type"]), 0.0)
            zone_pen = 0.0 if c["base_zone_code"] == q["zone_code"] else 0.05
            match[a, b] = max(0.0, mt * q["priority_score"] / 100 - zone_pen) if mt else 0.0
    c_vec = -match.flatten()
    A_item = np.zeros((n, n * m))
    for a in range(n):
        A_item[a, a * m:(a + 1) * m] = 1
    A_crew = np.zeros((m, n * m))
    for b in range(m):
        A_crew[b, b::m] = 1
    cap = np.array([c["max_jobs_per_shift"] or 1 for c in usable])
    ub = (match.flatten() > 0).astype(float)
    res = milp(c_vec, constraints=[LinearConstraint(A_item, 0, 1), LinearConstraint(A_crew, 0, cap)],
               integrality=np.ones(n * m), bounds=Bounds(0, ub))
    x = np.round(res.x).reshape(n, m) if res.success else np.zeros((n, m))
    assigned, deferred = [], []
    for a, q in enumerate(items):
        b = int(np.argmax(x[a])) if x[a].sum() > 0 else None
        if b is None:
            reason = "crew capacity used by higher-priority items" if any(match[a] > 0) else f"no available {q['crew_type']} crew on shift"
            deferred.append({"dma_id": q["dma_id"], "rank": q["rank"], "reason": reason + "; next day shift starts 02:00Z (08:00 local)"})
        else:
            c = usable[b]
            assigned.append({"dma_id": q["dma_id"], "rank": q["rank"], "crew_id": c["crew_id"], "crew_name": c["crew_name"],
                             "crew_type": c["crew_type"], "assignee_role": c["assignee_role"], "action": q["action_label"],
                             "match": "exact" if c["crew_type"] == q["crew_type"] else "substitute",
                             "status": "PROPOSED: awaiting coordinator approval", "review_required": q["review_required"]})
    return {"assignments": assigned, "deferred": deferred, "desk_reviews": desk, "crews": cs,
            "solver": "scipy.milp (HiGHS)", "objective": round(float(-res.fun), 3) if res.success else None}
