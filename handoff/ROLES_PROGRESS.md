# Role-specific views: progress log

Goal: each role (coordinator, NRW analyst, crew lead) gets its own simple home screen and server-enforced permissions. Plain words first; technical evidence folded away.

Plan
1. [x] app/permissions.py: one table of who can do what, plain-language refusals, crew lead limited to own crew's jobs; /api/me
2. [x] Coordinator home "Tonight": "Needs your decision" inbox (approve crew trips, send unclear items to desk review, crew escalations)
3. [x] Analyst home "Desk review": not-a-leak / needs-a-crew decisions
4. [x] Crew lead home "My jobs": accept, start, done with outcome, need help
5. [x] Plain-language labels, evidence folded under "Show the evidence", tabs per role
6. [x] Tests, screenshots, Docker rebuild, docs (WALKTHROUGH), commit

Log
- Permissions table (app/permissions.py) enforced on case open/transition and model actions; /api/me. 31 tests pass.
- app/inbox.py + /api/inbox: plain-language tasks per role (coordinator decisions, analyst desk checks, crew jobs).
- Frontend: role-aware tabs, You-are switcher, coordinator 'Needs your decision' inbox, analyst Desk review, crew My jobs with map; plain labels; evidence folded; permission-aware buttons with reasons. End-to-end browser run passed with no errors.
- Fixed: closed districts were re-proposed; review reasons translated to plain words. 34 tests pass.
- Remaining: screenshots, Docker rebuild, WALKTHROUGH update.
- DONE: Docker rebuilt and verified end to end; demo state reset to baseline. 34 tests pass.
