# AquaSentinel, explained from zero

This is for the person presenting. Read it once with the app open at http://localhost:8000 beside it. By the end you should be able to explain every screen without notes, and know which line of the brief each part answers.

---

## Part 1. The problem, in plain words

Dhaka WASA pumps water into the city. A lot of it never gets paid for. That unpaid water is called non-revenue water (NRW). Some of it leaks out of broken pipes (real loss). Some reaches people but is never billed properly, because of broken meters, billing mistakes or illegal connections (apparent loss).

The city is split into district metered areas, or DMAs. Think of a DMA as a neighbourhood with a meter on every pipe that enters it. You know how much water went in (inflow) and how much customers were billed for (metered consumption). The gap between the two is the water you lost.

Every night, a control-room coordinator has to decide where to send a very small number of repair crews. The brief's example: one night crew, and five signals that disagree.

- Night flow is creeping up in one area. At 3 a.m. almost nobody uses water, so rising night flow usually means a leak.
- Citizens are complaining about low pressure somewhere else, but many complaints are the same social media post shared again and again.
- A billing batch just made consumption jump in a third area. That looks like more water, but it's an accounting artifact, not a leak.
- A pressure sensor stopped sending data.
- An old work order has been open for 13 days.

If the coordinator picks wrong, a crew digs where nothing is broken, and the real leak keeps running. If the software is overconfident on stale data, it misleads the person trusting it.

The brief asks for a platform that helps this person decide what to investigate first, shows why, says how sure it is, and keeps working safely when data is late, missing or contradictory.

One sentence to remember: **AquaSentinel tells a person where to look, why, and how sure it is. It never sends the crew itself.**

---

## Part 2. How it works, as a story about a team

Imagine the control room has four specialists and a referee.

1. **The meter reader (Temporal role).** Watches each DMA's numbers day by day and compares them with that DMA's own normal over the last 28 days. Not with other DMAs, not with fixed limits. It asks: is night flow up? Is unbilled water up? Did consumption jump without inflow moving (billing artifact)? Did consumption and inflow rise together (heatwave demand)? It uses robust statistics (median and spread), CUSUM (a classic change detector that catches slow drifts), a trend line and an Isolation Forest (a machine learning anomaly detector).

2. **The pipe engineer (Hydraulic role).** Looks at pressure events and work orders. A pressure drop with normal demand points to a leak. A pressure drop during a heatwave is partly explained by demand. It also knows when a pressure sensor has gone stale or offline. Its weights were learned with logistic regression, not guessed.

3. **The call-centre reader (Citizen reports role).** Reads complaints in Bangla, English and Banglish ("pani nai"). It re-checks the language label, finds symptoms (no water, low pressure, burst pipe), handles negation ("not waterlogged"), maps landmarks like "Beribadh" to a DMA, and collapses duplicates, including the same complaint posted once in English and once in Bangla. Ten complaints from four real people count as four.

4. **The analyst (Impact role).** Uses a trained LightGBM model to estimate the probability of a real physical leak. It also estimates how much water is being lost per day and checks which clinics, schools or hospitals are within 400 metres.

5. **The referee (Fusion policy).** Takes the four opinions and produces one ranked list. It is a set of readable rules, version `fusion-policy-1.4`, not another black box. Its most important job is handling disagreement:
   - many complaints but the meters are flat: verify first, don't dig, cap confidence at 0.55, review required;
   - consumption jumped but inflow didn't: billing artifact, desk review, no crew;
   - heatwave and leak at the same time: name both causes, rank only on the water demand can't explain;
   - sensor data stale: freeze the rank at the last good time, cut confidence, check the sensor first;
   - a role or the model is down: use what's left, say what's missing, require review.

The referee's final score is a weighted mix you can see on screen: loss likelihood 40%, impact 25%, citizen signal 15%, hydraulic stress 10%, work-order urgency 10%.

After the referee:
- a **crew optimizer** (a small integer program) proposes which crew goes where, respecting shifts and job limits, but only proposes;
- a **person** opens a case, assigns it, and the crew lead accepts, starts and resolves it;
- every step goes into an **audit trail**;
- what the crew found comes back as a **field outcome**, which is the real-world label to retrain on;
- the **model desk** (Model tab) keeps a log of every prediction with the exact inputs it saw, flags inputs the model never saw in training, trains a new "challenger" model on those field labels, tests it against the live "champion" on the same held-out data, and only lets it go live if it passes a four-rule gate and a person clicks Promote. One click rolls it back.

That last loop is the answer to the judges' point about building a system around the prediction. The prediction (P of a leak) is one part. Around it sit data checking, four specialists, a referee, a decision brief, cost in taka, human ownership, the field, the feedback loop, monitoring, fallbacks and a load test.

---

## Part 3. The website, screen by screen

### Top bar (always visible)
- Tabs: Command, Cases, Reports, Crews, Evidence, Model, Data, System.
- **Explain switch.** Turn it on and every part of the screen gets a small blue tag saying what it is and which part of the brief it answers. Use it when a judge asks "where is X?", or leave it on for the first minute of the demo.
- **Go live.** Plays a night of incoming data. Ten real complaints from the data pack arrive one at a time (Bangla, English, Banglish, with repeats), then a batch of meter readings, a billing batch, and two pressure sensors going quiet. Each record goes through the same intake checks as an uploaded file, so nothing is faked on screen. It takes about 35 seconds. The button turns red while it runs; press it again to stop.
- **Reset demo.** Asks first, then puts everything back to the starting point: data, cases, crew actions and the activity list. Use it before every run-through.
- **Live activity** (bottom right). Every complaint, reading, case step and ranking change shows up here the moment it happens, in plain words. Click a line to open that district. When the panel is folded, a blue number counts what you missed.
- "Readings to 22:14": the time of the newest reading the console has. It moves forward when new data lands. All data is synthetic, so demos repeat exactly.
- Green NORMAL or amber DEGRADED badge: the platform's own health in one word.
- "Acting as" menu: switch between coordinator, crew lead and NRW analyst. Every action is recorded under the chosen person. (Brief: users and roles.)

### Three people, three screens
Switch "You are" in the top right. The tabs and the home screen change, and the server enforces the same rules, so a refused button is also refused by the API.

| Who | Home screen | What they can do | What they cannot do |
|---|---|---|---|
| Control-room coordinator | **Tonight**: the headline, then "Needs your decision" | send crews, answer help requests, close finished work | train or promote the model |
| NRW analyst | **Desk review**: unclear signals to settle without a crew | mark "not a leak" with a reason, pass a case to the coordinator ("Needs a crew"), run the Model tab | send a crew |
| Crew lead (one per crew) | **My jobs**: their crew's jobs, in order, with a map and the Bangla message | accept, start, report what they found, ask for help | open cases, send crews, touch another crew's job |

**How the work moves between them:**
1. The coordinator sees "Send Night Acoustic Crew 1 to Mohammadpur Beribadh?" with the facts, the plan and the taka cost, and presses **Send crew**.
2. The crew lead sees the job, presses **Accept**, then **I'm on site**, then **Finished** and picks what they found.
3. If they found a leak that needs digging, it goes back to the coordinator as "Help asked for". Otherwise the coordinator gets "Work finished", with one button to close it.
4. The result is saved as a training example for the model. The district leaves the investigation queue and moves to a collapsed **Done** list, with a checkmark on the map. The headline and the crew plan stop counting it. When new readings arrive for that district, it comes back into the queue and is judged again on the fresh data, so a repair that didn't hold shows up again.
5. Unclear signals, such as Scenario B's ten complaints from four people, go to the analyst's desk instead. The analyst decides "not a leak" or "needs a crew", and "needs a crew" lands at the top of the coordinator's list.

Every card is written in plain words: what's happening ("Probably a hidden leak."), the facts behind it, the plan, and how sure the system is ("very likely", "fairly likely", "unsure"). The technical evidence is still one click away under **Show the evidence**. It opens by default for the analyst.

**Demo moment (10 seconds).** Switch to "Crew lead · Night Acoustic Crew 1", open City view, click Mirpur-10. The buttons are greyed out, with the reason underneath: "This job belongs to another crew. Only the control-room coordinator can send a crew." Switch back to the coordinator and they work.

### Command tab (the main screen)

**The headline.** One big sentence built from live data, for example "Leaks are costing Tk 4,800 a day. Start with Mohammadpur Beribadh." The line under it says what to do and how sure the system is. If the data goes stale, the background turns warm and the sentence changes. If the database is down, it says so.

**Role pills, top right of the headline.** Temporal, Hydraulic, Reports NLP, Impact, Loss model, each with a green dot. They turn red when one is down. Brief: "≥3 intelligence roles, easy to identify".

**The stakes strip (five numbers under the headline).**
- Cost of waiting, Tk per day: water being lost above normal right now, priced at Tk 25 per kilolitre, Dhaka WASA's reported production cost.
- Water lost to active events, kL per day.
- Enough water for N people: the same loss expressed as people at 150 litres a day. Dhaka rations supply, so lost water is water someone didn't get.
- Non-revenue water %: the citywide gap between inflow and billing.
- Needs a person: how many items carry a review flag.

Why it's there: a rank alone doesn't tell a manager why to act. Taka and people do. This is our "problem understanding" moment.

**Investigation queue (left column).** Every DMA, ranked. Each card shows rank, name, the score out of 100, the recommended next step, a confidence pill (high, medium, low), a taka-per-day chip, hypothesis chips (suspected loss, demand surge, billing artifact, report-driven), flags (review required, rank frozen, feed stale, unfamiliar input), the linked case, and a thin coloured bar showing which factors built the score. Brief: "ranked queue with explicit ranking factors".

**Detail panel (middle), top to bottom:**
1. Header: name, rank, score, confidence and the reason it's capped if it is.
2. Recommended next step, then the decision brief in the exact format the brief's example uses: PRIORITY CASE, Pattern, Evidence, Impact, Next step, Caveat. Brief section 8.
3. Economics strip: cost of waiting, water lost so far and for how many days, people-equivalent, NRW %, and the IWA leakage index (ILI). The ILI is the international measure of how leaky a network is compared with the minimum possible. We show it as "indicative" because Dhaka's low pressure sits outside the range the formula was calibrated for. Being honest about that is a point in our favour.
4. Bangla alert for field staff, generated from the same evidence fields, with a copy button. Brief: "Bengali alert sample".
5. "Why it ranks here": each factor's value times its weight equals its points. You can add them up yourself.
6. "Other explanations considered": leak, demand surge, sensor fault, billing artifact, customer-side issue, each with a support score. Brief: "show the alternatives you considered".
7. Four role tiles: what each specialist saw, with its own score and confidence.
8. "Where the signals disagree": the referee's conflict rules that fired, and how each was resolved. Brief: "fusion handles conflict".
9. Two small charts: night flow and unbilled water against the dashed baseline line. Hollow dots are generated history, clearly labelled. Brief: "extend history and label it".
10. "What people still decide". Brief: "make clear what humans still have to decide".
11. Case box: open a case, assign, escalate, audit trail.
12. Reports mapped to this DMA.

**Network map (right).** A real map of Dhaka (OpenStreetMap), greyed out so our layers stand out.
- By default it zooms to the neighbourhood around the selected district. You see the district boundary, the pink 400 m impact radius the Impact role uses, the clinics and schools inside it (H, C, S), the citizen reports, and the crew bases.
- **Expand** opens the whole city full screen. Esc or Close returns.
- District shapes are shaded by priority (pale blue to red) and outlined by confidence (green, amber, red). A dashed outline means a stale feed. Squares are real boundaries from the data pack. Circles are approximate areas, because the data pack only has boundaries for two districts, and the hover card says which.
- Pins show rank, district code and score. Black is the top three; blue is the one you selected. Hover any pin for the action, the taka cost of waiting, how many different people reported, and any unfamiliar-input warning.
- Purple dots are reports. Filled means the report had GPS. Hollow means it had none and was placed at the landmark it mentions, such as "Beribadh". Faded means it's an echo of another report and was counted once.
- Black squares are crew bases (approximate, at the crew's home zone). The dotted line is the optimizer's proposed trip, still awaiting approval.
- The four buttons above the map switch layers on and off.
- Tiles go through our own server and are saved on disk. Open the map once while online and it keeps working if the venue Wi-Fi drops. If tiles are missing, a "basemap offline" chip shows, and every layer above still works.

**Crew proposal (right).** The optimizer's suggestion, always labelled "awaiting coordinator approval". Brief: "crew limits" and "no auto-dispatch".

### Cases tab
Every case with its status, owner, who it was sent to, next step and linked work order. On the right, the audit trail: time, person, role, from-status to to-status. Export as CSV. Brief: "case: owner, status, at least one transition" and "case audit export".

Two safety rules you can demonstrate:
- Assigning a "review required" case without ticking "I reviewed the evidence" is refused (HTTP 428).
- Jumping straight from assigned to closed is refused (HTTP 409).

### Citizen reports tab
Every report with its language label and what we detected, symptoms, negations, the DMA it mapped to and how, and whether it's a duplicate and why. Below that, reports too vague to place, held for a person instead of guessed. Brief: "reads citizen reports without mistaking a viral post for the truth".

### Crews tab
Crews on record with shifts and availability, and the full optimizer proposal, including what was deferred because of crew limits.

### Evidence tab (our proof)
1. **Head to head.** We replayed 600 new simulated DMAs day by day through three methods:
   - the night-flow threshold rule most DMA programmes use ("alarm if night flow is 20% above normal");
   - CUSUM, a textbook change detector;
   - AquaSentinel.

   AquaSentinel finds 96.8% of leaks against 66.8%, 90% of small leaks against 20%, with 3.3% false alarms against 7.3%. Scored the way the international BattLeDIM benchmark scores (water saved minus wasted crew trips), it's worth 20% more. We gave the threshold rule every setting from 10% to 30%, and it lost at all of them. The same result held on four more random seeds. The grey caveat says it plainly: this is our simulator, not a utility's real history.
2. **Water balance by district.** The IWA-format table a WASA manager or regulator reads, with a CSV download.
3. **Field outcomes.** What crews actually found when they got there, and the hit rate. This is the data a real utility would retrain on.
4. **Loss model validation.** AUC 0.987 against 0.879 for night flow alone, plus results by condition. It also notes that we removed data-quality flags from the model after catching it using them as a shortcut.
5. **Water economics method.** Every assumption, with its source.

### Model tab (the system around the prediction)
This is the direct answer to "build a system around your prediction".
1. **Lifecycle strip.** Predict, log inputs, check range, crew finds out, train challenger, gate, person promotes, roll back if needed. Read it left to right; it's the whole idea in one line.
2. **Five cards.** The live model and whether it's the one we shipped, how many predictions are logged, how many field labels exist, how many of the latest predictions had unfamiliar inputs, and what the live model was trained on.
3. **Challenger panel.** Click **Train challenger** (about 8 seconds). It retrains on fresh simulated data plus every field outcome, weighting each real outcome 25 times a simulated one. Then it scores the live model and the challenger on the same held-out set and the same benchmark districts. Green means the challenger is better, red means worse.
4. **Promotion gate.** Four rules: AUC can't drop, false alarms can't rise by more than a point, leaks found can't drop by more than a point, net taka value can't drop by more than 2%. If any fails, the Promote button stays grey. In our runs the gate usually blocks: the challenger finds the same leaks but sends crews on more wasted trips. That's the gate doing its job, and a good thing to show.
5. **Model history.** Every train, promote and rollback, with who did it. Same audit table as cases.
6. **Prediction log.** Each district's P(loss), score and rank from the latest run. A blue "unfamiliar input" chip means one of the inputs was outside the range seen in training (Mirpur-10's night-flow z-score, right now). The model still answers, but you should trust it a bit less, and the impact tile in the detail panel says so.

### Data tab
Upload a CSV. It's checked against the data pack's schemas. Bad rows are rejected with a reason and logged, and good rows still load. Brief: "schema validation, invalid rows rejected and logged".

### System tab
- Scenario replay buttons A to E, Reset to baseline, the holdout self-test and the invalid-ingest test.
- Fault injection: switch off the loss model, the database or any single role, and watch the platform degrade in the open. Brief section 10.
- Readiness JSON and recent fusion decisions. Links to Prometheus metrics and API docs.
- Grafana runs separately at http://localhost:3000. Brief: "observability".

### Field view (http://localhost:8000/field)
A phone page for the crew lead, in Bangla by default with an English toggle. It shows their jobs, why each was picked, daily loss, cost of waiting, the Bangla alert, nearby clinics and schools, a "open in maps" button, and the next legal steps: accept, start, resolve with an outcome, or escalate. Each tap goes through the same case rules and audit trail as the control room.

---

## Part 4. The story to tell (about 7 minutes, teaching style)

Each beat says what to say and where to point.

1. **Set the scene (Reset demo, then Tonight).** "It's 10 p.m. in Dhaka. One night crew, five signals that disagree. Let me show you how a coordinator decides." Point at the stakes strip: "Right now waiting costs Tk 4,800 a day. That's the daily water of about 1,280 people."
2. **Teach the idea of a baseline.** Click Mohammadpur Beribadh (rank 1). Point at the night-flow chart: "Every neighbourhood is compared with its own last 28 days, never with other places. Night flow is 17% above its own normal, and the unbilled water rose with it."
3. **Teach the four specialists.** Scroll to the role tiles: "Four specialists each look at one kind of evidence. Meters, pipes and pressure, what citizens say, and what's at stake."
4. **Teach the referee.** Point at "Why it ranks here": "The referee is rules you can read. Every weight is on screen. You can add up the score yourself." Then the decision brief: "It's in the exact format the brief asked for, and in Bangla for the field crew."
5. **Show disagreement (Scenario B or C, whichever the judge picks).**
   - B: "Ten complaints in 18 minutes. Four real people. Meters flat. So the system says verify, don't dig, and caps its own confidence."
   - C: "The pressure sensor went quiet. The score stays put, because we can't see new data. The confidence drops from 0.83 to 0.37, because we know we can't see."
6. **Show a human owns it (Cases or the case box).** Try to assign without ticking review. It's refused. Tick it, assign. Open the field view on a phone: "The crew lead gets it in Bangla, accepts it, and every step is in the audit trail."
7. **Show it's better than today (Evidence tab).** "We raced it against the rule utilities use now. Same data, one day at a time. 97% of leaks found against 67%, with fewer wasted trips."
8. **Show it doesn't break (System tab).** Switch off the loss model: fallback ranker, everything flagged for review. Switch it back on.
9. **Close the loop (Field view, then the Model tab).** In the field view, resolve a case as "leak repaired". Open the Model tab: field labels went from 0 to 1. Click Train challenger. "The crew's answer is now a training label. The new model is tested against the live one on the same data. Here the gate blocked it because it would send crews on more wasted trips, so nothing changed. If it had passed, a person would still have to press Promote, and one click rolls it back. That's the system around the prediction." Point at the blue "unfamiliar input" chip on Mirpur-10: "And when the model sees something it was never trained on, it tells you."

10. **Show it is live (Go live).** Press Go live and stop talking for ten seconds. Complaints about Dhanmondi land in the activity panel one by one: "Read as Bangla: no water. Same complaint as RPT-B-0001, counted once." Dhanmondi climbs the list. Then the meter readings arrive, the panel says "flow looks normal", and Dhanmondi drops back. "Ten messages, four people, flat meters. The system rose to the complaints and came back down when the meters disagreed. That's the brief's report-flood case, happening live." Then the Jatrabari billing batch: "billed use jumped, looks like a billing error, not a leak." Then two sensors go quiet and the ranks freeze. Press Reset demo when you are done.

---

## Part 5. Brief checklist: where each item lives

| Brief asks for | Where to point |
|---|---|
| ≥2 ingest source types | Data tab, ingest runs (metrics, reports, work orders, pressure, crews, sites, gazetteer) |
| ≥3 intelligence roles | Role pills on Command; four role tiles in the detail panel |
| Fusion handles conflict, emits confidence / review_required | "Where the signals disagree"; confidence pill; review chips |
| Ranked queue with visible factors | Queue cards and "Why it ranks here" |
| ≥2 risk pattern types with evidence | Hypothesis chips and "Other explanations considered" |
| Lower confidence on missing, late or conflicting data | Scenario C; confidence caps line in the header |
| Case workflow with audit | Case box, Cases tab, field view |
| Operator UI, not a notebook | The whole app |
| Map and Bangla alert | Command map; Bangla alert box; field view |
| Scenarios A to E, B and C live | System tab replay buttons |
| Invalid rows rejected and logged | System → Invalid-ingest test; Data → Rejected rows |
| Model down → fallback ranker | System → Fault injection |
| DB issue → cached read-only | System → Database down |
| One role down → fuse the rest | System → role checkboxes |
| Observability | Grafana (port 3000), /metrics, /ready |
| System around the prediction | Model tab: prediction log, unfamiliar-input flags, challenger, gate, promote, rollback |
| Users and roles | "You are" switcher: each role has its own home, tabs and permissions (server-enforced, tested) |
| Where is each requirement? | Explain switch in the top bar |
| Load test | docs/LOADTEST.md: about 1,300 to 1,900 requests a second, 0 errors |
| Safe wording, no theft claims | "suspected loss", "needs verification" everywhere |

---

## Part 6. Questions judges are likely to ask

**Isn't this just a dashboard on top of a model?** No. The model is one of four inputs. The referee handles disagreement, cuts confidence on bad data and decides the safe next step. The case workflow, field view and feedback loop turn a prediction into an action someone owns, and an outcome the system learns from.

**How do you know it's good?** Three ways:
- the Evidence tab benchmark against the industry rule;
- the holdout self-test from the data pack (the injected leak is caught at P 0.999, and the negative control is left alone at P 0.009);
- all five scenarios behave as the brief requires, with 34 automated tests.

**Your data is synthetic. Doesn't that make the results meaningless?** It limits them, and we say so on screen. That's why we measure change against each DMA's own baseline rather than absolute numbers, and why the field outcome log exists: it collects the real labels a utility would retrain on.

**How does the model improve, and what stops a bad update?** Every prediction is logged with its inputs. When a crew resolves a case, the outcome is joined to the prediction made before the visit, and that pair is a label. A challenger trains on those labels, and it goes live only if it passes the four-rule gate on held-out data and a person promotes it. Rollback is one click, and every step is audited.

**What if the city changes and the model goes stale?** Each prediction is checked against the range of every input seen in training. Out-of-range inputs show as an "unfamiliar input" chip on the queue and in the prediction log, and Prometheus counts them (aqua_model_ood_items), so a dashboard can alert on drift.

**Why not use minimum night flow directly, like the textbooks?** Dhaka buildings refill underground and rooftop tanks at night, so a lot of night water is legitimate. The textbook method would call that leakage. Change against the DMA's own normal handles it.

**What if the model is wrong?** It never acts alone. Low confidence means review required. Nothing is dispatched without a person, and assigning a flagged case without confirming review is refused by the API.

**What happens when the database dies mid-shift?** The queue keeps showing the last good snapshot, read-only, with a red banner. Writes are refused cleanly. Try it in the System tab.

**Could WASA run this tomorrow?** It runs with one command (docker compose up), has health checks, metrics, a Grafana dashboard, Kubernetes manifests and a load test. What it needs from WASA is their real DMA data and a few months of field outcomes to retrain on.

---

## Words to use and avoid

Use: suspected loss, needs verification, unusual pattern, proposes, a person decides.
Avoid: theft, fraud, confirmed leak (until a crew confirms it), "the AI decided".
