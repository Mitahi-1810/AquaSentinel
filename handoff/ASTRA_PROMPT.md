# Prompt for the improvement pass

You are taking over a working hackathon submission in this folder and making it better. Another agent will audit your work afterwards against the evidence you leave behind, so every claim you make has to be reproducible from files and commands in this folder. An improvement nobody can verify will be counted as no improvement. Hiding a regression will be counted as worse than the regression itself.

## What this is

NeuraHack 2026 final. The brief is `NeuraHack_2026___AI_Hackathon_Problem_Statement.pdf` and the data is in `Data_Pack/`. Read both in full before you touch anything. The task is a Water Loss & Leak Prioritization Command Platform for a utility operator. Judging covers the operator UI, at least three intelligence roles feeding a fusion layer, a ranked queue with visible factors, a case workflow with an audit trail, scenarios A to E (B and C replayable live), resilience, deployment, observability, a load test, a data note and a responsible-design note.

The current solution is called AquaSentinel. Read these before changing code:

- `README.md`, `docs/ARCHITECTURE.md`, `docs/VALIDATION.md`, `docs/RESILIENCE.md`, `docs/DATA_NOTE.md`, `docs/RESPONSIBLE_DESIGN.md`, `docs/LOADTEST.md`
- `docs/JOURNAL.md`, the timestamped build log. It records the bugs already found and fixed (model leakage through data-quality flags, stale cache after reset, scenario E score not dropping, and others). Don't reintroduce them.
- Code: `app/` (FastAPI + SQLite). The roles are in `app/roles/` (temporal, hydraulic, reports, impact), with `app/fusion.py` (policy `fusion-policy-1.4`), `app/optimizer.py`, `app/cases.py`, `app/scenarios.py`, `app/pipeline.py` and `app/static/` (UI). Tests are in `tests/test_platform.py` and the load test is in `loadtest/loadtest.py`.

## Step 0: freeze the baseline (do this before any edit)

1. The folder isn't a git repo yet. Run `git init`, add a `.gitignore` covering `var/`, `__pycache__/`, `.venv/` and `*.pyc`, then commit everything as `baseline: AquaSentinel before improvement pass`. Every later change goes in its own small commit with a message saying what changed and why. Don't squash and don't rewrite history. The auditor will read `git log -p` from the baseline commit onwards.
2. Capture the baseline evidence into `handoff/evidence/before/`, saving the raw stdout of each command to a file:
   - `python3 -m app.cli bootstrap` → `bootstrap.txt`
   - `python3 -m app.cli queue` → `queue.txt`
   - `python3 -m app.cli replay A` through `replay E` → `scenario_A.txt` … `scenario_E.txt` (run `python3 -m app.cli bootstrap` before each replay so each one starts from a clean state)
   - `python3 -m app.cli holdout` → `holdout.txt`
   - `python3 -m pytest -q tests` → `tests.txt`
   - Start the server (`./run.sh`, or `uvicorn app.main:app --port 8000`) and run `python3 loadtest/loadtest.py --base http://localhost:8000` → `loadtest.txt`. Record the machine and any other load on it.
   - The model metrics (AUC, the baseline it's compared against, feature importances) from `app/models/loss_model_meta.json` → copy that file in.
3. If any baseline command fails, write down exactly how and stop to think. Don't "fix" the baseline numbers.

## Step 1: find the weaknesses, then rank them

Before writing code, write `handoff/PLAN.md`. List the ten most valuable improvements you can see, each with the judging criterion it serves, the expected gain, the risk, and how you'll measure it. Then rank them by gain for the risk taken and work down the list. Some starting points (not a checklist, and you may disagree with any of them):

- Intelligence quality: the loss model is trained on simulated episodes (AUC 0.987, against 0.879 for night-flow z alone). Can you show it generalises better? For example: leave-one-DMA-out validation, calibration (reliability curve, Brier score), a held-out episode type it never trained on, or honest uncertainty on the predicted probability. Any new metric has to be computed without ground-truth tags leaking into features.
- Reports NLP: Bangla, English and Banglish symptom reading is lexicon plus TF-IDF char n-grams. Measure precision and recall on the data pack's reports before and after any change.
- Fusion: weights are hand-set (loss 0.40, impact 0.25, citizen 0.15, hydraulic 0.10, urgency 0.10). Can you justify them, run a sensitivity analysis showing the top of the queue is stable, or learn them without overfitting five scenarios?
- Operator UX: anything that makes "where do I send a crew next, and why" faster to answer. Keep the factor breakdown visible.
- Resilience and ops: failure modes that aren't injectable or tested yet, alert rules, throughput under higher concurrency, and the SQLite single-writer limit.
- Explanations: the English and Bangla text is template-based. Correctness of the Bangla matters more than fluency.

## Hard constraints (breaking any of these makes the change a regression, whatever else improves)

1. All five scenarios must still behave as the brief requires: A is called a billing artifact with no crew sent; B gets duplicate and echo reports collapsed, confidence capped and field verification first; C puts the stale DMA into degraded mode, freezes its rank and cuts confidence, without touching other DMAs; D names both causes; E closes WO-8831, closes the linked case with an audit trail and drops the DMA's score. The holdout self-test must pass 2/2.
2. Human in the loop stays: the system proposes and a person decides. Assigning a `review_required` case without confirmation must still return HTTP 428, and illegal state jumps must still return 409.
3. No leakage: ground-truth or scenario tags may be used only for evaluation, never as model features or as tuning targets you then report as results. If you tune on something, say so and evaluate on something else.
4. Every existing test must pass. Add tests for everything new.
5. Keep the API contracts the UI uses working, and test the UI by actually loading it.
6. `docker compose up --build` must still come up healthy, with Prometheus scraping and Grafana provisioned.
7. Don't invent numbers. Every figure in docs or the UI has to come from a command the auditor can rerun.
8. Writing style for all prose (docs, UI strings, comments meant for people): plain, specific and human. No em dashes, no bold scattered through sentences, no "seamless/robust/cutting-edge/pivotal/leverage" vocabulary, no self-praise. Say what it does and how you know.
9. Don't delete documentation of limits. If you fix a limit, move it to a "fixed" note with the evidence.

## Step 2: build, one change at a time

For each change: make it, run the tests, rerun the scenario and holdout checks that could be affected, and commit. If a change makes anything worse and you can't fix it, revert it and log it as tried and reverted. That's a useful result, not a failure. Keep `docs/JOURNAL.md` going in its existing timestamped style, and update the affected docs (`VALIDATION.md`, `ARCHITECTURE.md` and so on) in the same commit as the code.

## Step 3: capture the after evidence

Rerun every command from Step 0 with the same settings on the same machine into `handoff/evidence/after/` under the same filenames, and add the outputs of any new evaluation scripts to both `before/` and `after/` (run them against the baseline commit with `git stash` or `git worktree`) so each one has a comparison. Then run `docker compose up --build` and record that it's healthy.

## Step 4: write `handoff/HANDOFF_REPORT.md` (this is what gets audited)

Use exactly these sections:

1. Summary: three to five sentences. Is the solution better overall, and on which judging criteria?
2. Change log: one row per commit, giving the commit hash, what changed, why, the files touched, and the judging criterion it serves.
3. Before/after metrics table: metric, before, after, delta, the command that reproduces it, and the evidence file. At minimum include test count and pass rate, model AUC and baseline, any calibration metric, NLP precision and recall if touched, the queue top 3 for baseline and for each scenario, holdout result, load test req/s, p95 and errors, and recompute time.
4. Scenario check: A to E, what the brief requires, before and after, with pass or fail.
5. Regressions and trade-offs: anything that got worse, even slightly, and why you accepted it. Write "none found" only if you actually checked, and list what you checked.
6. Tried and reverted: what didn't work, and the evidence.
7. Leakage and honesty statement: what data each new component trained or tuned on and what it was evaluated on.
8. How to verify: an exact command sequence, starting from `git checkout <baseline-hash>`, that lets the auditor reproduce both columns of the metrics table.
9. Open risks: what you'd want checked most carefully.

Aim high. The bar is "a utility could trust this", not "the demo works". But a smaller set of real, verified improvements beats a long list of unverified ones. When you're done, the auditor should be able to read the report, run section 8, and reach the same numbers without asking you anything.
