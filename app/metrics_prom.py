"""Prometheus metrics, exposed at /metrics."""
from prometheus_client import Counter, Gauge, Histogram

HTTP_REQS = Counter("aqua_http_requests_total", "HTTP requests", ["method", "path", "status"])
HTTP_LAT = Histogram("aqua_http_request_seconds", "HTTP request latency", ["method", "path"],
                     buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5))
INGEST_ROWS = Counter("aqua_ingest_rows_total", "Ingest rows by entity/outcome", ["entity", "outcome"])
ROLE_RUNS = Counter("aqua_role_runs_total", "Intelligence role executions", ["role", "outcome"])
ROLE_LAT = Histogram("aqua_role_seconds", "Intelligence role latency", ["role"],
                     buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1))
ROLE_UP = Gauge("aqua_role_up", "1 if the role produced output on the last fusion run", ["role"])
FUSION_RUNS = Counter("aqua_fusion_runs_total", "Fusion/ranking recomputations", ["mode"])
FUSION_LAT = Histogram("aqua_fusion_seconds", "Full pipeline (roles + fusion + ranking) latency",
                       buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5))
QUEUE_REVIEW = Gauge("aqua_queue_review_required", "Queue items flagged review_required")
QUEUE_DEGRADED = Gauge("aqua_queue_degraded_dmas", "DMAs in degraded (stale/offline) mode")
CASE_TRANSITIONS = Counter("aqua_case_transitions_total", "Case workflow transitions", ["to_status"])
SNAPSHOT_SERVED = Counter("aqua_cached_snapshot_served_total", "Responses served from cached snapshot (DB down)")
MODEL_OOD = Gauge("aqua_model_ood_items", "Ranked items whose features fall outside the loss model's training range")
PREDICTIONS = Counter("aqua_predictions_logged_total", "Per-DMA predictions written to the prediction log")
