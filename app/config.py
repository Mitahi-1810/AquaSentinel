"""Runtime configuration. Everything comes from environment variables; there are no hard-coded secrets."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_PACK = Path(os.environ.get("DATA_PACK", ROOT / "Data_Pack"))
VAR_DIR = Path(os.environ.get("VAR_DIR", ROOT / "var"))
DB_PATH = Path(os.environ.get("DB_PATH", VAR_DIR / "aquasentinel.db"))
LOG_DIR = Path(os.environ.get("LOG_DIR", VAR_DIR / "logs"))
INBOX_DIR = Path(os.environ.get("INBOX_DIR", VAR_DIR / "inbox"))
MODEL_DIR = Path(os.environ.get("MODEL_DIR", ROOT / "app" / "models"))
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN")  # optional; when set, admin/fault endpoints require X-Admin-Token
HISTORY_DAYS = int(os.environ.get("HISTORY_DAYS", "35"))
GENERATOR_SEED = int(os.environ.get("GENERATOR_SEED", "2026"))
WATCH_INBOX = os.environ.get("WATCH_INBOX", "1") == "1"

APP_VERSION = "1.0.0"
POLICY_VERSION = "fusion-policy-1.4"
FALLBACK_VERSION = "fallback-weighted-1.0"

# Operational thresholds (documented in docs/ARCHITECTURE.md)
STALE_FEED_MINUTES = 30          # a pressure sensor quiet for longer than this is treated as stale
METRICS_STALE_HOURS = 36         # newest daily metric row older than this counts as stale
CRITICAL_SITE_RADIUS_M = 400
REPORT_CLUSTER_WINDOW_H = 6

for d in (VAR_DIR, LOG_DIR, INBOX_DIR):
    d.mkdir(parents=True, exist_ok=True)
