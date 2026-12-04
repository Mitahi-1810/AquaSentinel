# Live demo run sheet (about 7 minutes). The judge picks B or C, so rehearse both.

Before the demo: `docker compose up` (or `./run.sh`), open http://localhost:8000, then System, then Reset to baseline.
Keep three more tabs ready: http://localhost:8000/field on a phone or a narrow window, http://localhost:8000/#tab=evidence, and Grafana at http://localhost:3000.

## 0. The stakes, then the queue (90 s, always do this)
1. Command tab, top strip. "Right now two districts are losing water above their own baseline. Waiting costs Tk 4,800 a day. That is the daily water of about 1,280 people, in a city that rations supply."
2. Queue #1, Mohammadpur Beribadh (DMA-GUL-014). Read the recommended next step: acoustic crew, verify before excavation. Then the brief underneath: night flow +17% against its 28-day baseline, +36 kL/day unbilled, WO-8831 open 13 days, clinic 163 m away. Confidence high, 0.83.
3. The economics strip: cost of waiting, water lost so far, people-equivalent, NRW 9.3%, indicative IWA leakage index band B. "We translate every rank into the units a WASA manager and a regulator use."
4. Scroll: factor bars (every weight visible), other explanations considered, the four role tiles feeding fusion, where the signals disagree, what people still decide.
5. Bangla alert: read the first sentence aloud.
6. Right panel: the crew proposal puts CREW-N1 on GUL-014 then MDP-007, marked "awaiting coordinator approval".

## Scenario B: report flood with flat SCADA (2 to 3 min)
1. System, Replay B. Read the diff: DHN-003 score 13.5 to 28.6, rank 4 to 3, report-driven, field verification.
2. Command, Dhanmondi Rd 27 West (DMA-DHN-003):
   - 10 reports collapse to 4 independent ones (4 explicit duplicates, 2 cross-language echoes).
   - Conflict "reports vs SCADA": citizen signal high but night flow flat and no unbilled water. Resolution: verification first, hydraulic confidence lowered, review required.
   - Confidence capped at 0.55. It does not overtake the two real leaks. Cost of waiting: Tk 0, because the meters show no loss.
   - Next step: call back reporters and check pressure at the landmark. No excavation.
3. Citizen reports tab: dedup reasons (explicit duplicate_of, the cross-lingual echo "WASA line dry Dhanmondi 27" and "ধানমন্ডি ২৭-এ পানি নেই"), negation, language re-detection.
4. Case flow: back to DHN-003, CASE-0003, Assign to CREW-N1 without ticking review. Blocked (HTTP 428). Tick "I reviewed the evidence". Assigned.
5. Open the field view tab. Select Night Acoustic Crew 1. The job is there in Bangla with the location and nearby sites. Tap accept, then start. Back in the console, Cases shows every actor, role and transition.

## Scenario C: stale or offline pressure (2 to 3 min)
1. System, Replay C. The banner turns amber: degraded districts GUL-014 and MDP-007.
2. Queue: GUL-014 shows feed stale, rank frozen 14:32Z, review required, confidence low 0.37 (was high 0.83). MDP-007 shows feed offline, confidence 0.26. DHN-003 stays live and medium. The degradation is per district.
3. Open GUL-014. Next step changes to restore and verify the pressure feed with a manual reading; do not act on stale data alone. The economics strip marks its inputs stale. The Bangla alert says the sensor data is late and confidence is low.
4. Key line: "The score did not change, because we cannot see new data. The certainty did, because we know we cannot see it."

## The proof (60 s, after either scenario)
Evidence tab. "Does it beat what utilities use today?" On 600 fresh simulated districts, run one day at a time: the night-flow threshold rule finds 67% of leaks and 20% of small ones. AquaSentinel with a two-night confirmation rule finds 97% and 90%, with 3.3% false alarms against 7.3%, and 20% more net value. Same result on four more seeds. Then point at the caveat in grey: our simulator, not their history, and the field outcome log is how a utility closes that gap.

## If asked for B and C together
Reset, Replay B, Replay C (either order). DHN-003 stays verification-first at 0.55, GUL-014 and MDP-007 go degraded with frozen rank. Covered by an automated test in both orders.

## Resilience encore (30 s each, if time allows)
- Tick Loss model down: the ranker switches to the fallback, every item is review required, the role pill turns red.
- Tick Database down: the queue still renders from the cached snapshot (red banner, read-only), assigning returns 503. Untick.
- Scenario E (for an end-to-end flow): WO-8831 closes, CASE-0001 walks to closed in the audit trail, GUL-014 drops from 79.5 to 29.1.
- Field outcome: resolve a job from the field view as "leak found and repaired". The Evidence tab's field outcomes panel updates its hit rate.

## If something goes wrong
- UI stuck: refresh (state is server-side). API down: `docker compose restart app` (state is kept in the volume).
- Wrong state: System, Reset to baseline (about 2 s).
