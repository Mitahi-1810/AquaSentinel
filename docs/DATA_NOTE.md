# Data note

All data is synthetic (the Data_Pack plus our own clearly labelled additions). No real customer PII is used.

## 1. What we ingest
| Source type | Files | Path |
|---|---|---|
| DMA metrics (time series) | `dma_metrics.csv`, scenario overlays | schema-validated CSV ingest |
| Citizen reports | `citizen_reports.csv`, `citizen_reports_burst.csv` | CSV ingest + NLP role |
| Work orders | `work_orders.csv`, `work_order_update.json` | CSV ingest + JSON merge by `wo_id` |
| Pressure telemetry | `pressure_events.csv`, `pressure_feed_status.json` | CSV + JSON (sensor status, flag-only overlays) |
| Master / context | `dma_master`, `critical_sites`, `crews`, `landmark_gazetteer`, `dma_boundaries.geojson` | CSV / GeoJSON |

## 2. Validation and known quirks handled
| Quirk (from brief) | Handling |
|---|---|
| `data_quality_flags` string in CSV, array in schema | split on `|` before validation |
| `assignee_role` written as literal `null` | coerced to null for nullable fields |
| Flag-only overlays (scenario C) | stored in `dma_flag_overlay`; last known values kept with their original `observed_ts`; overlay `ts` = when flags apply |
| Partial `duplicate_of` | explicit links + TF-IDF char n-gram similarity (≥ 0.72, ≤ 2 h, same DMA) + cross-lingual social-echo rule (same DMA + supply symptom, ≤ 30 min) |
| Wrong language labels | script + Banglish-lexicon re-detection; mismatch flagged (3 found in starter data: RPT-1010, RPT-1020, RPT-1003) |
| Missing `dma_id_hint` / lat-lon | gazetteer alias match → lat/lon nearest centroid (≤ 1.5 km); ambiguous roots ("Mirpur" alone) flagged `needs_review`, never guessed |
| Unknown `dma_id_hint` in a report | cleared and re-resolved (report not rejected) |
| `billing_batch` raises metered only | treated as the artifact signature; excluded from baselines |
| `invalid_ingest.csv` | 6/6 rejected and logged: negative value, invalid timestamp, unknown DMA, unknown flag, non-numeric, missing id |
| Extra columns (`notes_for_team_validation`) | kept, not validated |
| `ground_truth_tag` | stored for offline validation only; never read by any role, model or fusion rule |
| Night-flow sanity | rejected if `night_flow_kl_h ≥ inflow_kl / 24` (README invariant) |

Schema extensions (documented): `dma_metrics.source` (`starter:*`, `generated`, `scenario:X`, `api-*`, `inbox:*`,
`holdout_injection(completed)`), `dma_metrics.observed_ts`, `ingested_at`; tables `sensor_status`, `dma_flag_overlay`,
`cases`, `audit_log`, `ingest_rejects`, `ingest_runs`, `events`.

## 3. History extension (required)
Why: starter metrics cover 4 days for 3 DMAs and 1 day for 5. A temporal baseline needs weeks.

How (`app/augment.py`, seed `GENERATOR_SEED=2026`, `HISTORY_DAYS=35`): for every DMA we generate 35 daily rows before its
earliest starter row, anchored on that row's levels (c₀, nf₀, inflow₀):
- consumption = c₀ × weekday factor (Fri 0.955, Sat 0.975; Bangladesh weekend) × (1 + N(0, 1.2%))
- apparent loss = (inflow₀ − c₀) × (1 + N(0, 6%)), small and steady as the README describes; inflow = consumption + loss
- night flow = nf₀ × (1 + AR(1) noise, φ = 0.6, σ = 2.5%), capped below inflow/24
- ~4% of days flagged `estimated`, one day `interpolated`
- two labelled historical `billing_batch` artifacts (UTT-011, MOT-012) so baselines must be robust to known false positives

Labelling: every generated row has `source='generated'` in the DB, is drawn hollow in the UI sparklines, and is exported
to `var/generated/dma_metrics_generated.csv`. Starter rows are never modified. The temporal role reports the share of its
baseline that is generated (`baseline.generated_share`) and lowers confidence by 10% when it is > 50%.

Consequence to be aware of: because history is anchored on the first starter day, "change vs baseline" for DMAs with a single
starter day is change vs that day's level. That is correct for detecting new events, but it cannot reveal a leak already present on day 1.

## 4. Training data for the learned parts
The LightGBM loss model and the hydraulic logistic weights are trained on 4,000 simulated episodes (`app/train.py`) with
nine conditions mirroring the README signatures: normal, leak (gradual/step, 10–70% uplift), small leak (4–12%), billing
artifact (flag missing 30% of the time), heat surge, heat + leak, report flood without leak, stale feed with leak, stale
feed without leak. Heavier-tailed Student-t noise and per-DMA noise levels keep the problem from being trivially separable. Features
come from the production temporal role code (train/serve parity).

## 5. Holdout self-test
`holdout_injection.csv` supplies only night flow. Missing fields are completed (documented assumption):
`metered_consumption_kl` = last known; `inflow_kl` = last known + max(0, Δnight flow × 24) (night excess persists all day);
flag `estimated`. Result: BRD-005 (+65% night flow) → P(loss) 0.999 ✓; UTT-011 negative control → 0.009 ✓.

## 6. Assumptions
- Daily row at `T00:00Z` describes that day; an intraday overlay (B at 18:00Z) replaces that day's analysis row but keeps the original.
- Simulation clock = newest observed timestamp (not wall clock), so replays are deterministic.
- Pressure nominal 180 kPa (only relative deficit matters). Critical radius 400 m. Stale feed > 30 min.
- Channel credibility: call-centre / app / ward booth 1.0, social 0.4 (social is the most amplifiable channel).
- A work order closed with a `*_repaired` resolution retires earlier pressure events and reports for that DMA.

## 6a. Water economics assumptions (app/economics.py)

These figures do not change the ranking. They translate it into kilolitres, taka and people.

| Quantity | Value | Source or reason |
|---|---|---|
| Production cost | Tk 25 per kL | Dhaka WASA's managing director, as reported in the press. Real losses are valued at production cost. |
| Residential tariff | Tk 15.18 per kL | As reported in the press. Apparent losses are valued at tariff, because that water reached a customer. |
| UARL | (18 × Lm + 0.8 × Nc + 25 × Lp) × P litres per day | IWA Water Loss Task Force formula (Lambert et al.). Lp = 0 (meter at the property line). |
| Connections | population / 40 | Assumption: a Dhaka connection serves a multi-storey building. |
| Pressure | latest pressure event, else 180 kPa | Same nominal as the hydraulic role. |
| Night-day factor | 20 h | Converts a night-flow excess into a daily volume. FAVAD practice gives 16 to 24 h. |
| People-equivalent | 150 litres per person per day | Assumption for a Dhaka residential customer. |
| Crew shift | Tk 12,000 | Assumption, used for payback time and in the benchmark. |

The ILI is shown as an upper bound, because it treats all NRW as real loss, and it is flagged indicative. The UARL formula is calibrated for systems above 3,000 connections and 25 m pressure, and Dhaka DMAs sit below both. A field study of Ethiopian towns found the same formula gives unrealistically good ILIs in low-pressure systems, which is why we do not lean on it.

We do not estimate leakage from absolute minimum night flow (the BABE method). Dhaka buildings refill underground and rooftop tanks at night, so much of the night inflow is legitimate. An absolute method would call it leakage. We measure the new loss as change against each DMA's own baseline instead.

## 7. Limitations
- Synthetic everything; absolute magnitudes are meaningless, so all detection is relative to each DMA's own baseline.
- Simulated training data encodes our understanding of the signatures; it is not real utility history.
- Lexicon-based symptom extraction covers common phrasings only; unusual phrasing falls to "vague" (down-weighted, not dropped).
- Only 2 of 8 DMAs have polygons; extending geography was optional and not done.
- No public weather data was used (offline, CPU-only constraint); heat demand is inferred from the consumption-and-inflow signature.
