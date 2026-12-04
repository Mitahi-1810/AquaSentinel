"""ROLE 3: Citizen reports (BN / EN / Banglish NLP).

  * normalisation: Unicode NFC, Bangla digits to ASCII, chandrabindu stripped, case-folded;
  * language re-detection by script + a Banglish lexicon (fixes Banglish mislabelled as 'en');
  * symptom extraction with a trilingual lexicon and negation handling ("জলাবদ্ধতা না পানি নেই" = NOT waterlogging, no water);
  * landmark-to-DMA resolution: dma_id_hint, gazetteer alias match, lat/lon proximity. Ambiguous text ("Mirpur" alone)
    or a conflicting hint is flagged needs_review rather than guessed;
  * dedup: explicit duplicate_of plus TF-IDF char n-gram cosine similarity within a time window;
  * incident clustering per DMA (6 h window) with channel credibility weights. A viral social burst counts as
    ONE signal, not ten: the role reports 'effective independent reports', not raw counts.
"""
import math
import re
import unicodedata
from collections import Counter, defaultdict

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from ..config import REPORT_CLUSTER_WINDOW_H
from ..util import BN_DIGITS, clamp, haversine_m, parse_ts

CHANNEL_WEIGHT = {"call_center": 1.0, "app": 1.0, "ward_booth": 1.0, "social": 0.4}
BANGLISH = {"pani", "panir", "kom", "nai", "nei", "ashe", "ase", "ashena", "asena", "chap", "chaap", "matro", "ekdom",
            "khub", "bondho", "lagche", "kichu", "amader", "basay", "bari", "e", "te", "er", "dibe", "hocche", "hoy", "na"}
SYMPTOMS = {
    "no_water": ["পানি নেই", "পানি নাই", "পানি আসে না", "পানি আসেনা", "no water", "pani nai", "pani nei", "line dry",
                 "dry", "pani ashe na", "pani ase na", "শুকনা"],
    "low_pressure": ["চাপ কম", "চাপ খুব কম", "চাপ একদম কম", "low pressure", "pressure low", "pani kom", "trickle",
                     "কম পানি", "weak flow", "chap kom"],
    "leak_visible": ["leak", "লিক", "ফেটে", "burst", "পানি পড়ছে", "রাস্তায় পানি", "water on road", "gushing",
                     "pipe fata", "পাইপ ভাঙ"],
    "water_quality": ["ময়লা", "dirty", "smell", "গন্ধ", "ঘোলা", "brown water"],
    "waterlogging": ["জলাবদ্ধতা", "waterlogging", "flooded street"],
    "vague_help": ["help", "সাহায্য", "please"],
}
SUPPLY_SYMPTOMS = {"no_water", "low_pressure", "leak_visible"}
NEGATORS = ["না", "not", "no"]


def norm(text):
    t = unicodedata.normalize("NFC", text or "").translate(BN_DIGITS).replace("ঁ", "")  # drop chandrabindu
    t = t.lower()
    t = re.sub(r"[^\w\sঀ-৿]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def detect_language(text):
    bn = sum(1 for ch in text if "ঀ" <= ch <= "৿")
    latin_words = re.findall(r"[a-zA-Z]+", text)
    latin = sum(len(w) for w in latin_words if w.upper() not in {"DMA", "WASA"})
    if bn and latin:
        return "mixed", "bn+latin script"
    if bn:
        return "bn", "bangla script"
    tokens = {w.lower() for w in latin_words}
    hits = sorted(tokens & BANGLISH - {"na", "e", "te", "er"}) or sorted(tokens & {"e", "te"} if tokens & {"pani", "kom"} else set())
    if hits:
        return "mixed", f"banglish tokens: {', '.join(hits)}"
    return "en", "english"


def symptoms_of(ntext):
    found, negated = [], []
    for sym, phrases in SYMPTOMS.items():
        for p in phrases:
            p = norm(p)
            m = re.search(r"(?<![\wঀ-৿])" + re.escape(p) + r"(?![\wঀ-৿])", ntext)
            if m:
                after = ntext[m.end():m.end() + 4].strip().split(" ")[:1]
                if after and after[0] in NEGATORS and sym == "waterlogging":
                    negated.append(sym)
                else:
                    found.append(sym)
                break
    return sorted(set(found)), negated


class Gazetteer:
    def __init__(self, landmarks, dmas):
        self.entries = []
        for lm in landmarks:
            for a in [lm["landmark"]] + (lm["aliases"] or "").split("|"):
                a_n = norm(a)
                if a_n:
                    self.entries.append((a_n, lm["dma_id"], lm["landmark"]))
        self.entries.sort(key=lambda e: -len(e[0]))
        # ambiguous roots: first word of aliases that point to more than one DMA (e.g. "mirpur" / "মিরপুর")
        roots = defaultdict(set)
        for a_n, dma, _ in self.entries:
            roots[a_n.split(" ")[0].split("-")[0]].add(dma)
        self.ambiguous = {r: sorted(d) for r, d in roots.items() if len(d) > 1 and len(r) >= 4}
        self.dmas = dmas

    def match(self, ntext):
        hits = []
        for a_n, dma, lm in self.entries:
            if re.search(r"(?<![\wঀ-৿])" + re.escape(a_n) + r"(?![\wঀ-৿])", ntext):
                hits.append((a_n, dma, lm))
        dmas = sorted({h[1] for h in hits})
        if len(dmas) == 1:
            return {"dma_id": dmas[0], "alias": hits[0][0], "landmark": hits[0][2], "ambiguous": False}
        if len(dmas) > 1:
            return {"dma_id": None, "candidates": dmas, "ambiguous": True, "alias": hits[0][0]}
        for root, cands in self.ambiguous.items():
            if re.search(r"(?<![\wঀ-৿])" + re.escape(root) + r"(?![\wঀ-৿])", ntext):
                return {"dma_id": None, "candidates": cands, "ambiguous": True, "alias": root}
        return None

    def nearest(self, lat, lon, max_m=1500):
        best = None
        for d in self.dmas.values():
            dist = haversine_m(lat, lon, d["centroid_lat"], d["centroid_lon"])
            if dist <= max_m and (best is None or dist < best[1]):
                best = (d["dma_id"], dist)
        return best


def resolve_dma(r, gaz, known):
    ntext = norm(f"{r.get('landmark') or ''} {r['text']}")
    hint = r.get("dma_id_hint") if r.get("dma_id_hint") in known else None
    g = gaz.match(ntext)
    geo = gaz.nearest(r["lat"], r["lon"]) if r.get("lat") is not None and r.get("lon") is not None else None
    notes = []
    if hint and g and g.get("dma_id") and g["dma_id"] != hint:
        notes.append(f"hint {hint} conflicts with landmark '{g['alias']}' → {g['dma_id']}")
        return {"dma_id": hint, "method": "hint (conflict)", "confidence": 0.5, "needs_review": True, "notes": notes}
    if hint:
        conf = 0.95 if (g and g.get("dma_id") == hint) or (geo and geo[0] == hint) else 0.85
        return {"dma_id": hint, "method": "dma_id_hint" + (" + gazetteer" if g and g.get("dma_id") == hint else ""),
                "confidence": conf, "needs_review": False, "notes": notes}
    if g and g.get("dma_id"):
        conf = 0.85 if geo is None or geo[0] == g["dma_id"] else 0.6
        return {"dma_id": g["dma_id"], "method": f"gazetteer alias '{g['alias']}'", "confidence": conf,
                "needs_review": False, "notes": notes}
    if g and g.get("ambiguous"):
        if geo and geo[0] in g["candidates"]:
            return {"dma_id": geo[0], "method": f"ambiguous '{g['alias']}' resolved by lat/lon ({geo[1]:.0f} m)",
                    "confidence": 0.6, "needs_review": True, "notes": [f"'{g['alias']}' matches {', '.join(g['candidates'])}"]}
        return {"dma_id": None, "method": "ambiguous", "confidence": 0.0, "needs_review": True, "candidates": g["candidates"],
                "notes": [f"'{g['alias']}' matches {', '.join(g['candidates'])}; flagged for review, not guessed"]}
    if geo:
        return {"dma_id": geo[0], "method": f"lat/lon nearest centroid ({geo[1]:.0f} m)", "confidence": 0.6,
                "needs_review": False, "notes": notes}
    return {"dma_id": None, "method": "unresolved", "confidence": 0.0, "needs_review": True, "notes": ["no hint, landmark or coordinates"]}


def analyze_reports(reports, landmarks, dmas, as_of, repaired_at=None):
    gaz = Gazetteer(landmarks, dmas)
    known = set(dmas)
    ann = []
    for r in reports:
        n = norm(r["text"])
        lang, why = detect_language(r["text"])
        syms, neg = symptoms_of(n)
        loc = resolve_dma(r, gaz, known)
        ann.append({**r, "norm_text": n, "language_detected": lang, "language_reason": why,
                    "language_mislabelled": lang != r["language"], "symptoms": syms, "negated": neg,
                    "location": loc, "dma_id": loc["dma_id"], "dup_of": None, "dup_reason": None})
    # TF-IDF char n-gram similarity (language-agnostic, robust to spelling variants)
    if len(ann) >= 2:
        vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), min_df=1)
        X = vec.fit_transform([a["norm_text"] for a in ann])
        sim = cosine_similarity(X)
    else:
        sim = np.ones((len(ann), len(ann)))
    ids = {a["report_id"]: i for i, a in enumerate(ann)}
    order = sorted(range(len(ann)), key=lambda i: ann[i]["ts"])
    for pos, i in enumerate(order):
        a = ann[i]
        if a.get("duplicate_of") and a["duplicate_of"] in ids:
            a["dup_of"], a["dup_reason"] = a["duplicate_of"], "explicit duplicate_of"
            continue
        ti = parse_ts(a["ts"])
        best = None
        for j in order[:pos]:
            b = ann[j]
            if b["dma_id"] != a["dma_id"] or b["dup_of"]:
                continue
            if (ti - parse_ts(b["ts"])).total_seconds() > 2 * 3600:
                continue
            if sim[i, j] >= 0.72 and (best is None or sim[i, j] > best[1]):
                best = (b["report_id"], float(sim[i, j]))
        if best:
            a["dup_of"], a["dup_reason"] = best[0], f"text similarity {best[1]:.2f} (TF-IDF char 2-4g)"
            continue
        # cross-lingual echo: social post, same DMA, same supply symptom, within 30 min of an earlier social post
        if a["channel"] == "social" and a["dma_id"] and set(a["symptoms"]) & SUPPLY_SYMPTOMS:
            for j in order[:pos]:
                b = ann[j]
                if (b["channel"] == "social" and not b["dup_of"] and b["dma_id"] == a["dma_id"]
                        and set(b["symptoms"]) & set(a["symptoms"]) & SUPPLY_SYMPTOMS
                        and 0 <= (ti - parse_ts(b["ts"])).total_seconds() <= 1800):
                    a["dup_of"], a["dup_reason"] = b["report_id"], "same-incident social echo (same DMA + symptom, ≤30 min)"
                    break
    for a in ann:
        a["similarity_max"] = None
    # incident clustering per DMA
    per_dma = defaultdict(list)
    for a in ann:
        if a["dma_id"]:
            per_dma[a["dma_id"]].append(a)
    out = {}
    for dma_id in dmas:
        rs = sorted(per_dma.get(dma_id, []), key=lambda a: a["ts"])
        recent = [a for a in rs if 0 <= (as_of - parse_ts(a["ts"])).total_seconds() / 3600 <= 24]
        cut = (repaired_at or {}).get(dma_id)
        retired = [a for a in recent if cut and parse_ts(a["ts"]) < cut]
        if retired:
            recent = [a for a in recent if a not in retired]
        window = [a for a in recent if (as_of - parse_ts(a["ts"])).total_seconds() / 3600 <= REPORT_CLUSTER_WINDOW_H]
        eff, uniq = 0.0, []
        for a in recent:
            if a["dup_of"]:
                continue
            age_h = (as_of - parse_ts(a["ts"])).total_seconds() / 3600
            w = CHANNEL_WEIGHT.get(a["channel"], 0.5) * max(a["location"]["confidence"], 0.3) * math.exp(-age_h / 12)
            if not (set(a["symptoms"]) & SUPPLY_SYMPTOMS):
                w *= 0.5  # vague text such as "help dhanmondi water"
            eff += w
            uniq.append(a)
        dups = [a for a in recent if a["dup_of"]]
        channels = Counter(a["channel"] for a in recent)
        social_share = channels.get("social", 0) / len(recent) if recent else 0.0
        amplified = len(dups) >= 3 or (len(recent) >= 5 and social_share >= 0.7)
        score = 1 - math.exp(-eff / 2.5)
        sym = Counter(s for a in recent for s in a["symptoms"])
        loc_conf = float(np.mean([a["location"]["confidence"] for a in recent])) if recent else 0.0
        conf = clamp(0.35 + 0.15 * min(len(channels), 3) + 0.2 * loc_conf - (0.15 if amplified else 0))
        ev = []
        if retired:
            ev.append(f"{len(retired)} report(s) pre-date the confirmed repair and were retired")
        if recent:
            span = f"{recent[0]['ts'][11:16]}–{recent[-1]['ts'][11:16]}Z"
            ev.append(f"{len(recent)} reports in 24 h ({len(window)} in last {REPORT_CLUSTER_WINDOW_H} h, {span}); "
                      f"{len(dups)} duplicates removed → {len(uniq)} unique")
            ev.append("channels: " + ", ".join(f"{k}×{v}" for k, v in channels.most_common()))
            if sym:
                ev.append("symptoms: " + ", ".join(f"{k}×{v}" for k, v in sym.most_common()))
            if amplified:
                ev.append(f"amplification detected: {social_share:.0%} social, {len(dups)} copies; treated as one signal, not {len(recent)}")
            mis = sum(1 for a in recent if a["language_mislabelled"])
            if mis:
                ev.append(f"{mis} report(s) had a wrong language label (re-detected)")
        out[dma_id] = {"role": "reports", "available": True, "score": round(score, 3), "confidence": round(conf, 3),
                       "n_reports_24h": len(recent), "n_window": len(window), "n_unique": len(uniq),
                       "n_duplicates": len(dups), "effective_reports": round(eff, 2),
                       "channels": dict(channels), "social_share": round(social_share, 2), "amplified": amplified,
                       "symptoms": dict(sym), "evidence": ev,
                       "retired_pre_repair": len(retired),
                       "report_ids": [a["report_id"] for a in rs], "landmarks": sorted({a["landmark"] for a in recent if a.get("landmark")})}
    unresolved = [a for a in ann if a["location"]["needs_review"]]
    return out, ann, unresolved


def repaired_at(snap):
    """Latest confirmed repair per DMA (closed work order with a *_repaired resolution)."""
    out = {}
    for w in snap.work_orders:
        if w["status"] == "closed" and w["closed_at"] and (w["resolution_code"] or "").endswith("repaired"):
            ts = parse_ts(w["closed_at"])
            if w["dma_id"] not in out or ts > out[w["dma_id"]]:
                out[w["dma_id"]] = ts
    return out


def run(snap):
    out, ann, unresolved = analyze_reports(snap.reports, snap.landmarks, snap.dmas, snap.as_of, repaired_at(snap))
    snap.extras["reports_annotated"] = ann
    snap.extras["reports_review"] = unresolved
    return out
