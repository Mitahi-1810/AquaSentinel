"""Turns the ranking, the cases and the crew plan into a short to-do list for each person, in plain words.

The platform does the analysis. This module decides what each person needs to look at next and says it the way a
person would: what is happening, why we think so, what to do, and what it costs to wait. Every sentence is built from
stored evidence fields, as in explain.py, so nothing is invented."""
from . import cases, db, permissions

GIST = {
    "physical_loss": "Probably a hidden leak.",
    "billing_artifact": "Looks like a billing or meter-reading error, not a leak.",
    "demand_surge": "People are using more water, as on a hot day. Probably not a leak.",
    "report_driven_unverified": "Many complaints, but the meters look normal. Check before anyone digs.",
    "stale_pressure_feed": "The sensor has gone quiet, so we cannot see what is happening right now.",
}
DO = {
    "acoustic_verify": "Send a listening crew to find the leak before anyone digs.",
    "field_verify": "Call the people who complained and check the pressure on site. No digging.",
    "sensor_check": "Fix or check the sensor and take a pressure reading by hand.",
    "billing_review": "Check the bills and meter readings at the desk. No crew needed.",
    "dma_review": "Keep watching. This looks like demand, not a leak.",
    "monitor": "Nothing to do now.",
}
SURE = {"high": "Very likely", "medium": "Fairly likely", "low": "Unsure, check first"}
DESK_ACTIONS = {"field_verify", "sensor_check", "billing_review", "dma_review"}
ACTIVE = {"assigned", "acknowledged", "in_progress"}
OUTCOMES = [["leak_repaired", "Found a leak and fixed it"], ["leak_found_needs_excavation", "Found a leak, needs digging"],
            ["no_fault_found", "No leak found"], ["meter_or_billing_issue", "Meter or billing problem"]]
NOT_LEAK = [["billing_artifact_confirmed", "Billing or meter error"], ["no_fault_found", "Nothing wrong"],
            ["false_positive", "Hot-weather demand or a sensor fault"]]
WHY_CHECK = {
    "reports_vs_scada": "the complaints do not match the meters",
    "amplified social reports": "the same posts were shared many times",
    "possible data artifact": "it may be a billing or meter error",
    "balance_distorted": "the billing numbers look off",
    "stale_data": "the sensor data is late",
    "stale_metrics": "the meter data is late",
    "metrics_age": "the meter data is old",
    "fallback ranker": "the main model is down, so a simpler backup is ranking",
    "post_repair": "a repair just happened here",
}


def why_check(reasons):
    out = []
    for r in reasons or []:
        if r.startswith("confidence"):
            out.append("the system is not sure enough")
        elif r.startswith("role down"):
            out.append("part of the system is down")
        else:
            out.append(WHY_CHECK.get(r, r.replace("_", " ")))
    return "Check first: " + "; ".join(dict.fromkeys(out)) + "." if out else ""


RESOLUTION_PLAIN = dict(OUTCOMES + NOT_LEAK + [["leak_confirmed", "Leak confirmed"]])


def gist(it):
    h = set(it["hypotheses"])
    if {"physical_loss", "demand_surge"} <= h:
        return "Partly hot-weather demand, but more water is lost than the heat explains."
    for k in ("billing_artifact", "report_driven_unverified", "physical_loss", "stale_pressure_feed", "demand_surge"):
        if k in h:
            return GIST[k]
    return "Nothing unusual."


def facts(it):
    """Up to five short sentences, most telling first."""
    ro = it.get("_roles") or {}
    t, h, r, i = ro.get("temporal") or {}, ro.get("hydraulic") or {}, ro.get("reports") or {}, ro.get("impact") or {}
    day = t.get("day") or {}
    out = []
    if t.get("available"):
        if day.get("billing_artifact", 0) >= 0.5:
            out.append(f"Billed use jumped {day.get('cons_pct', 0):+.0f}%, but the water going in barely moved ({day.get('inflow_pct', 0):+.1f}%).")
        else:
            if day.get("nf_uplift_pct", 0) >= 5:
                out.append(f"Water flowing at night is up {day['nf_uplift_pct']:.0f}% on its usual nights.")
            if day.get("loss_delta_kl", 0) >= 5:
                out.append(f"About {day['loss_delta_kl']:.0f} kL a day more goes in than gets billed.")
        if day.get("demand_surge", 0) >= 0.5:
            out.append(f"Use and supply rose together ({day.get('cons_pct', 0):+.0f}%), as they do on hot days.")
    if r.get("n_reports_24h"):
        n, u = r["n_reports_24h"], r.get("n_unique", r["n_reports_24h"])
        extra = f", {n - u} repeat{'s' if n - u > 1 else ''} ignored" if n > u else ""
        out.append(f"{u} {'person' if u == 1 else 'people'} complained in the last day ({n} message{'s' if n > 1 else ''}{extra}).")
    if it.get("feed_status") in ("stale", "offline"):
        out.append("No fresh sensor readings, so the rank is on hold and confidence is lowered.")
    for s in [s for s in i.get("critical_sites", []) if s.get("within_radius")][:1]:
        out.append(f"{s['name']} ({s['site_type']}) is {s['distance_m']:.0f} m away.")
    for w in h.get("work_orders", [])[:1]:
        out.append(f"Work order {w['wo_id']} has been open {w['age_days']:.0f} days.")
    if it.get("ood"):
        out.append("One reading is unlike anything the model was trained on, so treat the score with care.")
    return out[:5]


def money(it):
    ev = ((it.get("economics") or {}).get("event") or {})
    return {"tk_day": ev.get("cost_of_waiting_tk_day") or 0, "people": ev.get("people_equivalent") or 0,
            "days": ev.get("days_running") or 0}


def _base(it, case):
    return {"dma_id": it["dma_id"], "dma_name": it["dma_name"], "rank": it["rank"], "score": round(it["priority_score"]),
            "gist": gist(it), "facts": facts(it), "do": DO.get(it["action"], it["action_label"]),
            "sure": SURE.get(it["confidence_band"], it["confidence_band"]), "band": it["confidence_band"],
            "money": money(it), "review_required": it["review_required"],
            "review_reason": why_check(it.get("review_reasons")),
            "case": {k: case[k] for k in ("case_id", "status", "assigned_to", "next_step", "resolution")} if case else None}


def _last_note(case_id):
    row = db.query_one("SELECT actor, actor_role, details FROM audit_log WHERE entity_id=? AND to_status='escalated' "
                       "ORDER BY id DESC LIMIT 1", (case_id,))
    if not row:
        return None, None
    import json
    d = json.loads(row["details"] or "{}")
    return f"{row['actor']} ({permissions.ROLE_LABEL.get(row['actor_role'], row['actor_role'])})", d.get("note") or d.get("next_step")


def build(res, who):
    items = {it["dma_id"]: it for it in res["items"]}
    open_cases = {c["dma_id"]: c for c in cases.list_cases() if c["status"] != "closed"}
    plan = res.get("dispatch_plan") or {}
    crews = plan.get("crews") or []
    crew_name = {c["crew_id"]: c["crew_name"] for c in crews}
    usable = [{"crew_id": c["crew_id"], "crew_name": c["crew_name"], "crew_type": c["crew_type"],
               "assignee_role": c.get("assignee_role")} for c in crews if c.get("usable")]
    role = who["role"]
    tasks, fyi = [], []
    # a district a crew just finished is not proposed again until new data shows a problem there
    recent_done = {c["dma_id"]: c for c in db.query(
        "SELECT * FROM cases WHERE status IN ('closed','resolved','false_positive') AND resolution IS NOT NULL "
        "AND updated_at >= ? ORDER BY updated_at", (_hours_ago(12),))}
    done_version = {c["dma_id"]: c for c in recent_done.values()}

    if role in ("coordinator", "system"):
        # 1. a crew or the analyst asked for a crew
        for c in open_cases.values():
            if c["status"] == "escalated" and c["dma_id"] in items:
                it = items[c["dma_id"]]
                by, note = _last_note(c["case_id"])
                t = _base(it, c) | {"kind": "escalation", "title": f"Help asked for at {it['dma_name']}",
                                    "who_asked": by, "note": note, "crews": usable,
                                    "buttons": [{"act": "send_crew", "label": "Send a crew", "style": "primary"}]}
                tasks.append(t)
        # 2. proposed crew trips
        for a in plan.get("assignments") or []:
            it, c = items.get(a["dma_id"]), open_cases.get(a["dma_id"])
            if not it or (c and (c["status"] in ACTIVE and c.get("assigned_to") == a["crew_id"]
                                 or c["status"] in ("escalated", "resolved", "false_positive"))):
                continue
            if a["dma_id"] in done_version and not c:
                d = done_version[a["dma_id"]]
                fyi.append(f"{it['dma_name']} was handled a short while ago ({RESOLUTION_PLAIN.get(d['resolution'], d['resolution']).lower()}). "
                           "It is not proposed again until new readings show a problem.")
                continue
            busy = c and c["status"] in ACTIVE and c.get("assigned_to")
            tasks.append(_base(it, c) | {
                "kind": "trip", "title": f"Send {a['crew_name']} to {it['dma_name']}?",
                "crew": {"crew_id": a["crew_id"], "crew_name": a["crew_name"], "assignee_role": a.get("assignee_role")},
                "crews": usable, "note": f"Currently with {str(busy).replace('_', ' ')}. Sending this crew hands the job over." if busy else None,
                "buttons": [{"act": "send_crew", "label": "Send crew", "style": "primary"}, {"act": "dismiss", "label": "Not now"}]})
        # 3. finished work waiting to be closed
        for c in open_cases.values():
            if c["status"] in ("resolved", "false_positive") and c["dma_id"] in items:
                it = items[c["dma_id"]]
                tasks.append(_base(it, c) | {
                    "kind": "close", "title": f"{it['dma_name']}: work finished",
                    "gist": f"Result: {RESOLUTION_PLAIN.get(c.get('resolution') or '', c.get('resolution') or 'recorded')}.",
                    "facts": ["Closing it files the result. It also becomes a training example for the model."],
                    "do": "Close the case.", "buttons": [{"act": "close_case", "label": "Close case", "style": "primary"}]})
        desk = [it for it in res["items"] if _desk_item(it, open_cases.get(it["dma_id"]))]
        if desk:
            fyi.append(f"{len(desk)} unclear {'signal is' if len(desk) == 1 else 'signals are'} with the NRW analyst for a desk check: "
                       + ", ".join(it["dma_name"] for it in desk) + ".")
        stale = [it["dma_name"] for it in res["items"] if it.get("feed_status") in ("stale", "offline")]
        if stale:
            fyi.append(f"No fresh sensor data from {', '.join(stale)}. Their rank is on hold until readings return.")
        working = [c for c in open_cases.values() if c["status"] in ("acknowledged", "in_progress")]
        if working:
            fyi.append("Crews at work: " + ", ".join(f"{crew_name.get(c['assigned_to'], c['assigned_to'])} at {items[c['dma_id']]['dma_name']}"
                                                     for c in working if c["dma_id"] in items) + ".")

    if role == "nrw_analyst":
        for it in res["items"]:
            c = open_cases.get(it["dma_id"])
            if not _desk_item(it, c):
                continue
            q = _desk_question(it)
            tasks.append(_base(it, c) | {"kind": "desk", "title": f"{it['dma_name']}: {q}", "choices": NOT_LEAK,
                                          "buttons": [{"act": "not_leak", "label": "Not a leak"},
                                                      {"act": "needs_crew", "label": "Needs a crew", "style": "primary"}]})
        try:
            from . import modelops
            st = modelops.status()
            waiting = [c for c in st["challengers"] if c["gate"]["passed"] and c["model_version"] != st["champion"]["model_version"]]
            if waiting:
                fyi.append(f"A new model passed its tests and is waiting for you to put it live: {waiting[0]['model_version']}.")
            if st["labelled_outcomes"]:
                fyi.append(f"{st['labelled_outcomes']} field result{'s are' if st['labelled_outcomes'] > 1 else ' is'} ready to train on.")
        except Exception:
            pass
        n_ood = sum(1 for it in res["items"] if it.get("ood"))
        if n_ood:
            fyi.append(f"{n_ood} district{'s have' if n_ood > 1 else ' has'} a reading the model has not seen before.")

    if role == "crew_lead":
        mine = permissions.crew_of(who)
        for c in open_cases.values():
            if (c.get("assigned_to") or "").upper() != mine or c["dma_id"] not in items:
                continue
            it = items[c["dma_id"]]
            step = {"assigned": [{"act": "accept", "label": "Accept job", "style": "primary"}],
                    "acknowledged": [{"act": "start", "label": "I'm on site, start work", "style": "primary"}],
                    "in_progress": [{"act": "finish", "label": "Finished: report what you found", "style": "primary"}],
                    "escalated": []}.get(c["status"])
            if step is None:
                continue
            if c["status"] != "escalated":
                step = step + [{"act": "help", "label": "Need help"}]
            d = db.query_one("SELECT centroid_lat, centroid_lon FROM dma_master WHERE dma_id=?", (c["dma_id"],)) or {}
            tasks.append(_base(it, c) | {"kind": "job", "title": it["dma_name"], "buttons": step, "choices": OUTCOMES,
                                          "bn": it["explanation"]["text_bn"], "lat": d.get("centroid_lat"), "lon": d.get("centroid_lon"),
                                          "waiting": "Waiting for the control room to send help." if c["status"] == "escalated" else None})
        if not tasks:
            fyi.append("No jobs for your crew right now. New jobs appear here as soon as the control room sends them.")

    tk = sum(t["money"]["tk_day"] for t in tasks if t["kind"] in ("trip", "escalation"))
    return {"me": permissions.me(who), "tasks": tasks, "fyi": fyi, "headline": _headline(role, tasks, tk)}


def _hours_ago(h):
    from datetime import datetime, timedelta, timezone
    return (datetime.now(timezone.utc) - timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _desk_item(it, c):
    if c and c["status"] not in ("new",):
        return False
    return (it["review_required"] or it["action"] in DESK_ACTIONS or "billing_artifact" in it["hypotheses"]
            or "report_driven_unverified" in it["hypotheses"] or bool(it.get("ood")))


def _desk_question(it):
    h = set(it["hypotheses"])
    if "billing_artifact" in h:
        return "a billing error, or a real loss?"
    if "report_driven_unverified" in h:
        return "lots of complaints, but are they real?"
    if it.get("feed_status") in ("stale", "offline"):
        return "the sensor is silent. Was anything happening?"
    if it.get("ood"):
        return "an unusual reading. Can we trust the score?"
    if "demand_surge" in h:
        return "hot-weather demand, or a leak hiding in it?"
    return "worth a crew, or not?"


def _headline(role, tasks, tk):
    n = len(tasks)
    if role in ("coordinator", "system"):
        if not n:
            return "Nothing needs your decision right now."
        return f"{n} decision{'s' if n > 1 else ''} waiting" + (f". Waiting costs about Tk {tk:,.0f} a day." if tk else ".")
    if role == "nrw_analyst":
        return f"{n} case{'s' if n != 1 else ''} to check at the desk." if n else "Nothing to check at the desk right now."
    return f"{n} job{'s' if n != 1 else ''} for your crew." if n else "No jobs right now."
