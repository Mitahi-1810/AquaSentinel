# Validation: evidence for the intelligence roles

## Approach
1. Model validation: 5-fold stratified CV on 4,000 simulated, labelled episodes (9 conditions), compared with the
   "single global anomaly score" baseline the brief calls insufficient.
2. Scenario validation: replay A–E against the expected behaviour in the brief (automated in `tests/test_platform.py`).
3. Holdout self-test: `holdout_injection.csv` (positive + negative control).
4. Starter ground truth: `ground_truth_tag` rows checked offline. They are never used by any role.

## 1. Loss-likelihood model (Role ④, LightGBM)
| Metric | Value |
|---|---|
| CV ROC-AUC | 0.987 |
| CV PR-AUC | 0.984 |
| Brier score | 0.035 |
| Baseline: night-flow z-score alone | 0.879 |
| Hydraulic role alone (logistic) | 0.763 |

Mean predicted P(loss) by condition (out-of-fold):
| Condition | mean P(loss) | accuracy @0.5 | Reading |
|---|---|---|---|
| normal | 0.058 | 0.965 | |
| leak | 0.994 | 0.997 | |
| small leak (4–12%) | 0.871 | 0.895 | hardest true leaks |
| billing artifact | 0.001 | 1.000 | not fooled by negative balance |
| heat surge | 0.028 | 0.983 | not fooled by demand |
| heat + leak | 0.979 | 0.975 | finds the leak under the surge |
| report flood, no leak | 0.037 | 0.982 | not fooled by viral reports |
| stale feed + leak | 0.648 | 0.630 | uncertain, as it should be: the leak is invisible in frozen data |
| stale feed, no leak | 0.054 | 0.979 | |

Top features (gain): loss_z, nf_z, unexplained_by_demand, cons_z, effective_reports, nf_uplift_pct, social_share, cusum_stat.
All four roles contribute to the model, and therefore to the rank.

### The leakage we caught
v1 of the simulator scored AUC ≈ 1.000 with `data_stale` as a top feature: every stale episode was a leak, so the model
learned "stale feed means leak". That is exactly the overconfidence on stale data the brief forbids. Fixes: stale-but-normal episodes
added, data-quality flags removed from the model (staleness is policy, enforced by confidence caps), heavier-tailed noise.
The final model scores a little lower and is much harder to fool.

## 2. Hydraulic weights (Role ②, learned)
Logistic regression on the same episodes: bias −1.37, pressure +1.50, pressure-unexplained-by-demand +1.90,
suspected-leak WO +1.99, WO age −0.04 (age carries no signal once WO type is known).

## 3. Scenario outcomes (all automated tests pass)
| ID | Expected (brief) | Observed |
|---|---|---|
| Baseline | | GUL-014 #1: night flow +17% vs 28 d baseline, +36 kL/d unbilled, WO-8831 open 13 d, clinic 163 m, NRW 36–52 kL/d, *acoustic verify before excavation*, conf high 0.83 |
| A | Artifact vs physical loss; adjust confidence | JTR-002 → `billing_artifact` (metered +38%, inflow +0.8%, balance negative); desk review, no crew; review_required; P(loss) 0.00 |
| B | Report-driven suspicion, verification-first, dedup | DHN-003: 10 reports → 4 independent (4 explicit duplicates + 2 cross-lingual echoes); amplified; `report_driven_unverified`; field verification, no excavation; conf capped 0.55; review_required; rises to #3 without passing the true leaks |
| C | Degraded mode, timestamps, no false certainty | GUL-014 stale (last live 14:32Z, 3.5 h) → conf 0.37 low, rank frozen at 14:32Z; MDP-007 offline (10:05Z) → conf 0.26; DHN-003 stays live/medium; banner DEGRADED; action sensor check; last readings shown with their original timestamp |
| D | Multi-cause narrative | MDP-007: `physical_loss` + `demand_surge`: "consumption +17% explained by demand, but 157 kL/d unbilled + night flow +65% are not"; also DMAs with 48 h-old metrics drop to low confidence |
| E | Case closed in audit; rank refresh | WO-8831 closed (owner crew_lead_night preserved, closed_at, leak_repaired, notes in audit); CASE-0001 auto-walked new→…→closed; pre-repair signals retired; GUL-014 79.5 → 29.1, #1 → #2 |

## 4. Holdout self-test
| DMA | Night flow | Uplift | P(loss) | Predicted | Truth |
|---|---|---|---|---|---|
| BRD-005 | 14.2 | +65% | 0.999 | physical_leak_onset | physical_leak_onset ✓ |
| UTT-011 | 11.1 | −1% | 0.009 | ok | ok ✓ |

## 5. Starter ground-truth tags (offline check)
| Row | Tag | Our day classification |
|---|---|---|
| GUL-014 11-30 | (untagged) | physical_loss 0.62 (nf z 2.8): early warning one day before the tagged onset |
| GUL-014 12-01 | physical_leak_onset | physical_loss 1.00 (nf z 6.2, CUSUM alarm) ✓ |
| MDP-007 11-29 | heat_demand_surge | demand_surge 0.64, physical_loss only 0.23 (consumption and inflow up, night flow flat) ✓ |
| MDP-007 11-30, 12-01 | physical_leak_onset | physical_loss ✓ |
| DHN-003 11-30 | billing_batch_artifact | billing_artifact (excluded from baseline) ✓ |

## 6. NLP role checks
- Language re-detection corrected 3 starter labels: RPT-1010 "Mirpur 10 e shower e pani kom" en → Banglish; RPT-1020 en → Banglish; RPT-1003 mixed → bn.
- Negation: "ধানমন্ডি ২৭ জলাবদ্ধতা না পানি নেই" → symptom `no_water`, `waterlogging` negated.
- Ambiguity: "Mirpur e pani nai" → candidates MDP-007, MDP-019 → `needs_review`, no DMA guessed (unit test).

## Shipped model on a fresh simulator seed

Run `PYTHONPATH=. python3 handoff/tools/model_check.py`. The model trained on seed 11. This check scores 1,000 new episodes from seed 7919, fixed in the plan before scoring. ROC-AUC is 0.9958, compared with 0.9102 for night-flow z alone. Brier loss is 0.0208 overall and 0.1087 on the 98 stale episodes. Lower Brier loss means the probabilities are closer to the outcomes. Only six predictions land between 0.6 and 0.8, so that bin gives little evidence of calibration. The JSON includes counts and observed frequencies for all occupied bins. These are new draws from the same generator. Field calibration remains unknown.

The historical hydraulic-only value in the first table was scored on the logistic model's training rows in app/train.py. Its metadata field name includes “cv”, but that value is an in-sample estimate. The loss model CV metrics use out-of-fold predictions.

The release scenario checks also compare every DMA's rank and score across scenario C, count the explicit and social copies under B, and require closure events for both entities under E. Run `python3 -m pytest -q tests -k 'scenario or workflow or holdout'`.

## Against the methods utilities use today

The full head-to-head is in [BENCHMARK.md](BENCHMARK.md). In short, on 600 fresh simulated districts scored one day at a time: the night-flow threshold rule (+20%) found 66.8% of leaks with 7.3% false alarms. CUSUM found 92.3% with 57.7%. The AquaSentinel model with a two-night confirmation rule found 96.8% with 3.3%, caught 90.1% of small leaks against 19.8%, and had 20% more net value under a BattLeDIM-style economic score. It won on both leaks found and false alarms on four further seeds.

## B and C replayed together

The brief says tied teams may be asked to replay B and C on the same baseline. `test_b_and_c_together_on_same_baseline` runs both orders. DHN-003 stays verification-first with confidence at or below 0.55, GUL-014 and MDP-007 stay degraded with frozen rank, and the top three order is unchanged.
