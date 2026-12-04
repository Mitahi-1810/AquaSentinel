# Improvement order

The order reflects operator impact, how easily a change can be checked and how much production behavior it touches.

| Rank | Change | Criterion | Expected gain | Risk | Measurement |
|---|---|---|---|---|---|
| 1 | Fail readiness when the ranking pipeline raises | Deployment, resilience | A scheduler can detect an unusable service even if SQLite answers | Accidentally rejecting usable role fallback | Inject an exception, a role fault and recovery through the readiness route |
| 2 | Publish the fallback snapshot atomically | Resilience | Readers keep the previous complete queue during a failed write | Temporary file buildup | Interrupt publication and read the fallback before and after |
| 3 | Check the shipped loss model on fresh simulator draws | Intelligence | Measure discrimination and calibration outside the training sample, including stale episodes | Same simulator can reproduce training assumptions | Fix seed 7919 and 1000 episodes before evaluation, report Brier and reliability bins |
| 4 | Reuse serialized DMA evidence within a computed ranking | Operator app, load test | Faster repeated evidence reads | Serving old case or fault state | Exercise updates, forced recompute, unknown DMA and concurrent reads, compare load curves |
| 5 | Keep evidence aligned with the selected DMA during rapid clicks | Operator safety | Prevent late responses from replacing the selected case | Browser timing sensitivity | Delay the first response and select another DMA |
| 6 | Audit fusion weight sensitivity | Intelligence | Show how much weight changes move the queue | Tiny sample | Compare rank sets under predeclared perturbations |
| 7 | Measure multilingual symptom extraction | Intelligence | Identify missed negations | Subjective labels | Independently annotate held-out reports and report precision and recall |
| 8 | Show stale-snapshot age in the case panel | Operator app | Clarify when evidence was last refreshed | Confusion between simulation and wall time | Browser check during a database fault |
| 9 | Exercise overlapping B and C replays | Ingest | Check simultaneous report and telemetry uncertainty | Order effects | Compare both replay orders |
| 10 | Measure multi-writer contention | Deployment | Bound the SQLite operating range | A local laptop is unlike a utility deployment | Record write latency, errors and audit consistency |

Start with independently verifiable changes. Keep performance comparisons on the same local server configuration. The existing Compose service owns port 8000, so native benchmarks use 127.0.0.1:18000 and a separate database.
