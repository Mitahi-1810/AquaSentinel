# Benchmark: AquaSentinel against the rules utilities run today

Rerun with `python -m app.benchmark` (about 15 seconds on a laptop). The result is written to `app/models/benchmark.json`, served at `GET /api/benchmark` and shown on the Evidence tab.

## The question

A DMA programme usually alarms on a fixed night-flow threshold: if tonight's minimum night flow is some percentage above normal, send someone. Our claim is that AquaSentinel finds more real leaks, sooner, with fewer wasted crew trips. This benchmark tests that claim on equal terms.

## Setup

Each detector sees the same daily series for a district, one day at a time, with no look-ahead. The days run from day 36 to day 59 of a 60-day series.

| Detector | What it does |
|---|---|
| Night-flow threshold | Alarm when night flow is more than 20% above the trailing 28-day median. Also run at 10%, 15% and 30%. |
| CUSUM | One-sided CUSUM on night flow (k = 0.5, h = 4), no attribution. A standard statistical change detector. |
| AquaSentinel temporal role | Role 1 on its own: robust baseline with guard band, night flow plus unbilled water, CUSUM, trend, billing and demand attribution. Alarm at P(physical loss) ≥ 0.5. |
| AquaSentinel model, single day | The shipped LightGBM loss model. Alarm at P ≥ 0.5. |
| AquaSentinel model, two-night rule | The same model with the rule a control room would apply before sending a crew: two days in a row at P ≥ 0.5, or one day at P ≥ 0.9. |

To keep the comparison fair, the model only gets metrics features. Pressure, work orders and citizen reports are switched off, because the threshold rule and CUSUM never see them.

The test districts are 600 fresh episodes from seed 2026. The model was trained on seed 11 and has never seen them. The mix is 152 normal, 186 leak, 66 billing batch artifacts (flag missing 30% of the time), 63 heat demand surges lasting 3 to 6 days, 61 heat plus leak, and 72 frozen feeds. Leak size runs from 4% to 70% of night flow, with slow or step onset.

## Scoring

The scoring follows the idea behind the BattLeDIM 2020 leak detection benchmark (Vrachimis et al., 2022): a detection counts only inside a time window, and the final score is economic.

- A leak counts as found if the first alarm comes within 7 days of onset.
- Any alarm before onset, or in a district with no leak, is a false alarm. Each one costs a wasted crew shift, valued at Tk 12,000 (assumption).
- Finding a leak is worth the water it would otherwise have lost: leak rate × (30 − days to detection) × Tk 25 per kL. Thirty days stands for how long a leak runs before it surfaces or a routine survey finds it (assumption). Tk 25 per kL is Dhaka WASA's reported production cost.

## Results (seed 2026, 600 districts)

| Detector | Leaks found | Small leaks (4–12%) | Mean days to detect | False alarm rate | Net value |
|---|---:|---:|---:|---:|---:|
| Night-flow threshold +20% | 66.8% | 19.8% | 1.30 | 7.3% | Tk 80,87,572 |
| Night-flow threshold +10% | 91.5% | 75.3% | 0.92 | 52.0% | Tk 59,16,127 |
| Night-flow threshold +15% | 81.0% | 46.9% | 1.21 | 21.3% | Tk 76,81,843 |
| Night-flow threshold +30% | 45.7% | 0.0% | 1.50 | 1.3% | Tk 70,19,211 |
| CUSUM | 92.3% | 79.0% | 1.37 | 57.7% | Tk 54,21,782 |
| AquaSentinel temporal role | 95.5% | 86.4% | 0.55 | 28.0% | Tk 79,29,477 |
| AquaSentinel model, single day | 99.2% | 97.5% | 0.40 | 12.3% | Tk 91,47,970 |
| AquaSentinel model, two-night rule | 96.8% | 90.1% | 0.61 | 3.3% | Tk 97,22,846 |

Read it this way. The best threshold setting by net value (+20%) finds two leaks in three and misses four small leaks in five. Lowering the threshold to catch more leaks sends crews to nothing half the time. The AquaSentinel model with the two-night rule finds 97% of leaks and 90% of small ones, with fewer false alarms than any threshold below 30%, and is worth 20% more than the best threshold.

The single-day model is the most sensitive (99.2%) but raises 12.3% false alarms. The two-night rule gives up 2.4 points of recall to cut false alarms by almost three quarters. We ship the two-night rule as the recommended operating point.

## Robustness: four more random seeds

| Seed | Threshold: found / false alarms | AquaSentinel two-night: found / false alarms | Net value, threshold → AquaSentinel |
|---|---|---|---|
| 101 | 64.9% / 8.7% | 96.4% / 3.0% | Tk 77.5 lakh → Tk 95.0 lakh |
| 202 | 66.4% / 8.7% | 95.8% / 1.8% | Tk 73.1 lakh → Tk 91.8 lakh |
| 303 | 67.8% / 9.5% | 98.2% / 4.2% | Tk 77.1 lakh → Tk 93.1 lakh |
| 404 | 67.2% / 8.0% | 95.8% / 2.5% | Tk 82.7 lakh → Tk 100.0 lakh |

AquaSentinel found more leaks with fewer false alarms on every seed.

## What this does not prove

- The test districts come from our own simulator, built to the signatures in the data pack README. The model was trained on episodes from the same generator family, so this result is best read as "the method works on data that behaves like the brief describes". A utility would rerun the same script on its own labelled history. The field outcome log in the app (Evidence tab) collects exactly that label.
- The economic constants (Tk 12,000 per crew shift, 30-day horizon) are assumptions. They are parameters in `app/benchmark.py` and printed in the output, so anyone can change them and rerun.
- Real DMA programmes often add engineering judgment on top of the threshold rule. We compare against the rule, not against an experienced engineer.
