# Role-specific views: progress log

Goal: each role (coordinator, NRW analyst, crew lead) gets its own simple home screen and server-enforced permissions. Plain words first; technical evidence folded away.

Plan
1. [x] app/permissions.py: one table of who can do what, plain-language refusals, crew lead limited to own crew's jobs; /api/me
2. [ ] Coordinator home "Tonight": "Needs your decision" inbox (approve crew trips, send unclear items to desk review, crew escalations)
3. [ ] Analyst home "Desk review": not-a-leak / needs-a-crew decisions
4. [ ] Crew lead home "My jobs": accept, start, done with outcome, need help
5. [ ] Plain-language labels, evidence folded under "Show the evidence", tabs per role
6. [ ] Tests, screenshots, Docker rebuild, docs (WALKTHROUGH), commit

Log
- Permissions table (app/permissions.py) enforced on case open/transition and model actions; /api/me. 31 tests pass.
- app/inbox.py + /api/inbox: plain-language tasks per role (coordinator decisions, analyst desk checks, crew jobs).
