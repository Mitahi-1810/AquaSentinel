"""Structured JSON logging with PII redaction. Fusion, case and ingest events all go through here."""
import json
import logging
import sys
from logging.handlers import RotatingFileHandler

from .config import LOG_DIR
from .util import iso, redact, utcnow


class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            "ts": iso(utcnow()),
            "level": record.levelname,
            "logger": record.name,
            "msg": redact(record.getMessage()),
        }
        extra = getattr(record, "extra_fields", None)
        if extra:
            payload.update({k: redact(v) if isinstance(v, str) else v for k, v in extra.items()})
        return json.dumps(payload, ensure_ascii=False, default=str)


def setup_logging():
    root = logging.getLogger("aqua")
    if root.handlers:
        return root
    root.setLevel(logging.INFO)
    fmt = JsonFormatter()
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    fh = RotatingFileHandler(LOG_DIR / "app.jsonl", maxBytes=5_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(sh)
    root.addHandler(fh)
    root.propagate = False
    return root


def log_event(logger_name, msg, **fields):
    logging.getLogger(f"aqua.{logger_name}").info(msg, extra={"extra_fields": fields})


def log_warn(logger_name, msg, **fields):
    logging.getLogger(f"aqua.{logger_name}").warning(msg, extra={"extra_fields": fields})
