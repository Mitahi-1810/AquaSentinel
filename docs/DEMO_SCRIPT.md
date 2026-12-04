# Live demo run sheet (≈ 6 min). The judge picks B or C, so rehearse both.

Before the demo: `docker compose up` (or `./run.sh`) → open http://localhost:8000 → System → Reset to baseline.
Keep a second tab on http://localhost:3000 (Grafana) or http://localhost:8000/metrics.

## 0. Baseline: the queue at a glance (60 s, always do this)
1. Command tab. "Sim clock 2025-12-01 16:14 UTC (22:14 Dhaka). One night crew available."
2. Queue #1 DMA-GUL-014: open it and read the decision brief: night flow +17% vs 28-day baseline, +36 kL/d unbilled,
   WO-8831 open 13 days, clinic 163 m away, NRW band 36–52 kL/d → *acoustic crew: verify before excavation*. Confidence HIGH 0.83.
3. Point at the four role tiles → fusion → factor bars (all visible, all weighted) → alternatives → what humans decide.
4. Bangla alert: read the first sentence aloud.
5. Right panel: the MILP proposal puts CREW-N1 (2 jobs/shift) on GUL-014 then MDP-007, marked "PROPOSED: awaiting coordinator approval".

## Scenario B: report flood with flat SCADA (2–3 min)
1. System → Replay B. Read the diff: DHN-003 score 13.5 → 28.6, rank #4 → #3, *report-driven*, *field_verify*.
2. Command → DMA-DHN-003:
   - Pattern "Citizen report cluster (amplified)". Evidence: 10 reports → 4 unique.
   - Fusion conflict reports_vs_scada: "citizen signal high but night flow +0%, balance Δ ~0 kL" → *verification-first; hydraulic
     confidence lowered; review_required*.
   - Confidence capped at 0.55 ("report-driven, unverified by SCADA"). It does not overtake the two real leaks.
   - Next step: call back reporters + field pressure check, no excavation.
3. Citizen reports tab: show dedup reasons (explicit duplicate_of, cross-lingual echo "WASA line dry Dhanmondi 27" ↔ "ধানমন্ডি ২৭-এ পানি নেই"),
   negation ("জলাবদ্ধতা না" = not waterlogging), language re-detection.
4. Case flow: back to DHN-003 → CASE-0003 → Assign / send to CREW-N1 *without* ticking review → blocked (428). Tick
   "I reviewed the evidence" → assigned. Switch actor to Crew lead → Acknowledge → Start work. Cases & Audit → audit trail
   shows every actor, role and transition.

## Scenario C: stale / offline pressure (2–3 min)
1. System → Replay C. Banner turns DEGRADED: "Degraded DMAs: GUL-014, MDP-007".
2. Queue: GUL-014 chips feed stale · rank frozen 14:32Z · review required, confidence LOW 0.37 (was HIGH 0.83).
   MDP-007 feed offline · rank frozen 10:05Z, confidence 0.26. DHN-003 stays live and medium. The degradation is per DMA.
3. Open GUL-014: Caveat "pressure feed STALE since 14:32Z (3.5 h); metric overlay flags estimated/stale; last known readings
   retained from 2025-12-01T00:00Z; rank frozen". Next step changes to restore/verify pressure feed + manual reading; do not act on stale data alone.
   Bangla alert: "সেন্সর থেকে তথ্য আসতে ২০৮ মিনিট দেরি হচ্ছে … আস্থা কম".
4. Key line: *"The score did not change, because we cannot see new data. The certainty did, because we know we cannot see it."*

## Resilience encore (30 s each, if time allows)
- Tick Loss model down → ranker switches to *fallback-weighted-1.0*, every item review_required, pill turns red.
- Tick Database down → queue still renders from the cached snapshot (red banner, read-only); assigning returns 503. Untick.
- Scenario E (if asked for an end-to-end flow): WO-8831 closed → CASE-0001 walks to closed in the audit → GUL-014 79.5 → 29.1.

## If something goes wrong
- UI stuck → refresh (state is server-side). API down → `docker compose restart app` (state is kept in the volume).
- Wrong state → System → Reset to baseline (about 2 s).
