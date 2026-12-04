# Responsible-design note

## Human review boundaries: what the system will and will not do
| The system DOES | The system NEVER does |
|---|---|
| Rank DMAs for investigation and explain why | Dispatch a crew by itself. Every assignment is a human action in the case workflow |
| Propose a crew plan under shift/capacity limits | Execute that plan. It is labelled "PROPOSED: awaiting coordinator approval" |
| Recommend the *safest* next step (verify, acoustic survey, sensor check, desk review) | Recommend excavation without verification, or control valves |
| Flag a possible billing/metering artifact for desk review | Change billing or service, or call anything theft or illegal use |
| Say "suspected loss", "needs verification", "unusual pattern" | State certainty it does not have |
| Lower confidence and freeze ranks on stale/missing data | Raise priority from data it cannot currently see |

Enforced in code, not just in the UI
- `review_required` items cannot be assigned unless a human sends `confirm_review=true`. Otherwise the API returns HTTP 428.
  The UI shows a checkbox listing the review reasons.
- Case state machine: illegal jumps (e.g. `assigned → closed`) return 409. Only an NRW analyst or coordinator can mark `false_positive`.
- Every action is audited with actor, role, simulation time and wall time, and is exportable as CSV.
- `illegal_connection_review` (schema category) is treated as a review category only; the platform has no verdict field.

## Decisions that stay human (listed per item in the UI)
- approve or reject any dispatch;
- excavate only after acoustic or pressure verification;
- decide whether a report cluster reflects a network problem;
- validate billing batches and document false positives;
- wait for feed recovery or verify manually when telemetry is stale.

## Uncertainty
- Confidence is computed, banded (high / medium / low) and capped by data condition: stale feed ≤ 0.50, offline ≤ 0.35, stale
  metrics ≤ 0.45, fallback ranker ≤ 0.60, report-driven ≤ 0.55, amplified reports ≤ 0.60. Caps are listed on each item.
- The loss model deliberately has no data-quality features: an early version learned "stale feed means leak", and we removed
  that shortcut (see VALIDATION). Staleness is handled only by explicit policy.
- A viral social burst is counted as *effective independent reports* (10 reports became 4 in scenario B), not raw volume.
- Explanations are templates bound to stored evidence fields (EN and Bangla). There is no free-text generation, so no reading
  can be invented. The generator tag is shown under every alert.

## Documented false positives and limitations
| False-positive source | How it is handled |
|---|---|
| Billing batch (metered ↑, inflow flat) | pattern `billing_artifact`, balance channel ignored, desk review (scenario A) |
| Heat demand surge (metered and inflow ↑ together, night flow flat) | pattern `demand_surge`; leak only if unbilled water / night flow rise beyond demand (scenario D) |
| Report flood / social amplification | dedup, echo detection, channel weights, confidence cap, verification-first (scenario B) |
| Stale telemetry | frozen rank, sensor-check action (scenario C) |
| Ambiguous landmark ("Mirpur") | flagged for review, not guessed |
| Pre-repair signals | retired after a confirmed repair (scenario E) |

## Privacy and security hygiene
- Synthetic identities only; operator names in the UI are role labels (Coordinator-1, CREW-N1, Analyst-1). There are no name, phone or account fields in the data model.
- Complaint text is cleaned at ingest: Bangladeshi phone numbers (Latin and Bangla digits) and emails are replaced with [PHONE] and [EMAIL] before storage. An automated test checks it.
- Logs redact the same patterns before writing.
- Need-to-know access: each role sees only its own work, and the API enforces it (HTTP 403 with a reason). A crew lead can only update their own crew's jobs. Every case step records who, which role and when.
- On-premises by design: no cloud AI or LLM calls, fonts bundled, map tiles fetched and cached by the server so operators' browsers never contact a third party, no analytics.
- Districts are ranked, never households or people. No theft verdicts, billing changes or valve control.
- All input validated (schemas, pydantic models, size limit on raw uploads); report text is HTML-escaped in the UI.
- No hard-coded secrets: `ADMIN_TOKEN` (optional, protects scenario/fault/reset endpoints) and the Grafana admin password come from the environment.
- Container runs as a non-root user.

Known gaps for production: the role picker in the demo stands in for single sign-on; the SQLite file is not encrypted at rest; complaint pins use the GPS the citizen shared and should be snapped to a landmark or a 100 m grid; and free-text names are not detected (that needs a Bangla and English name-recognition model). A retention rule (for example, complaint text deleted after 90 days, keeping counts) should be set with WASA.

When the operator selects another DMA, the detail panel clears the previous case controls while it loads. A late response from an earlier selection cannot replace the current evidence or controls. The delayed-response browser check runs against the actual queue.
