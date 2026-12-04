import math
import re
from datetime import datetime, timezone

BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
EN_TO_BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})$")


def parse_ts(value):
    """Strict ISO-8601 parse; returns an aware UTC datetime or raises ValueError."""
    if value is None or not isinstance(value, str) or not ISO_RE.match(value.strip()):
        raise ValueError(f"invalid timestamp: {value!r}")
    return datetime.fromisoformat(value.strip().replace("Z", "+00:00")).astimezone(timezone.utc)


def iso(dt):
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utcnow():
    return datetime.now(timezone.utc)


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def to_bn_digits(s):
    return str(s).translate(EN_TO_BN_DIGITS)


def clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def fmt_age(minutes):
    if minutes is None:
        return "unknown"
    if minutes < 90:
        return f"{int(round(minutes))} min"
    if minutes < 48 * 60:
        return f"{minutes / 60:.1f} h"
    return f"{minutes / 1440:.1f} d"


PII_PATTERNS = [
    (re.compile(r"(?:\+?88)?01[3-9]\d{8}"), "[PHONE]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[EMAIL]"),
    (re.compile(r"(?:\+?88)?০১[৩-৯][০-৯]{8}"), "[PHONE]"),
]


def redact(text):
    if not isinstance(text, str):
        return text
    for pat, rep in PII_PATTERNS:
        text = pat.sub(rep, text)
    return text
