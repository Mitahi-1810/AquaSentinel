"""Who can do what. One table, enforced by the API and mirrored by the UI through /api/me.

Three people use the platform:
- the control-room coordinator decides who goes where and approves every crew trip;
- the NRW analyst checks unclear cases at the desk (billing errors, complaint-only signals, odd readings) and looks after the model;
- the crew lead works the jobs given to their own crew, from the field.

Refusals are written in plain words because they are shown to people, not developers."""

ROLE_LABEL = {"coordinator": "Control-room coordinator", "nrw_analyst": "NRW analyst", "crew_lead": "Crew lead", "system": "System"}

# action -> roles allowed. Case actions are named after the status they move a case to.
CAN = {
    "case.open": {"coordinator", "nrw_analyst", "system"},
    "case.assigned": {"coordinator", "system"},
    "case.acknowledged": {"coordinator", "crew_lead", "system"},
    "case.in_progress": {"coordinator", "crew_lead", "system"},
    "case.resolved": {"coordinator", "crew_lead", "nrw_analyst", "system"},
    "case.escalated": {"coordinator", "crew_lead", "nrw_analyst", "system"},
    "case.false_positive": {"coordinator", "nrw_analyst", "system"},
    "case.closed": {"coordinator", "nrw_analyst", "system"},
    "model.train": {"coordinator", "nrw_analyst"},
    "model.promote": {"coordinator", "nrw_analyst"},
    "model.rollback": {"coordinator", "nrw_analyst"},
}

WHY_NOT = {
    "case.open": "Only the coordinator or the NRW analyst can open a case. Tell the control room what you see.",
    "case.assigned": "Only the control-room coordinator can send a crew. Use \"Need help\" to pass it to them.",
    "case.acknowledged": "Only the crew lead on this job, or the coordinator, can accept it.",
    "case.in_progress": "Only the crew lead on this job, or the coordinator, can start work.",
    "case.resolved": "Only the crew on this job, the analyst or the coordinator can close out the work.",
    "case.escalated": "This role cannot escalate a case.",
    "case.false_positive": "Only the NRW analyst or the coordinator can decide it is not a leak.",
    "case.closed": "Only the coordinator or the NRW analyst can close a case.",
    "model.train": "Only the NRW analyst or the coordinator can train a new model.",
    "model.promote": "Only the NRW analyst or the coordinator can put a model live.",
    "model.rollback": "Only the NRW analyst or the coordinator can roll a model back.",
}

# Field actions a crew lead may take only on their own crew's job.
CREW_OWN_JOB = {"case.acknowledged", "case.in_progress", "case.resolved", "case.escalated"}


class Denied(Exception):
    def __init__(self, msg):
        super().__init__(msg)
        self.code = 403


def crew_of(who):
    """A crew lead acts under their crew's ID (CREW-N1), as the field view does."""
    name = (who.get("name") or "").upper()
    return name if who.get("role") == "crew_lead" and name.startswith("CREW-") else None


def check(who, action, case=None):
    role = who.get("role")
    if role not in CAN.get(action, set()):
        raise Denied(WHY_NOT.get(action, "Not allowed for this role."))
    if role == "crew_lead" and action in CREW_OWN_JOB:
        mine = crew_of(who)
        if not case or not mine or (case.get("assigned_to") or "").upper() != mine:
            raise Denied("This job belongs to another crew. You can only update your own crew's jobs.")


def allowed(who):
    return sorted(a for a, roles in CAN.items() if who.get("role") in roles)


def me(who):
    role = who.get("role")
    home = {"coordinator": "command", "nrw_analyst": "desk", "crew_lead": "jobs"}.get(role, "command")
    return {"name": who.get("name"), "role": role, "label": ROLE_LABEL.get(role, role), "crew_id": crew_of(who),
            "home": home, "can": allowed(who), "why_not": {a: WHY_NOT[a] for a in CAN if role not in CAN[a]}}
