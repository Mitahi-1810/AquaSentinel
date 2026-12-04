"""Template explanations in English and Bangla. Every sentence is bound to stored evidence fields; no LLM is used,
so no reading can be invented. Wording follows the guardrails: 'suspected loss', 'needs verification', 'unusual pattern'."""
from .fusion import ACTIONS
from .util import to_bn_digits

BN_AREA = {"DMA-GUL-014": "মোহাম্মদপুরের বেড়িবাঁধ", "DMA-DHN-003": "ধানমন্ডি রোড ২৭", "DMA-MDP-007": "মিরপুর-১০ ব্লক এ",
           "DMA-UTT-011": "উত্তরা সেক্টর ৭", "DMA-JTR-002": "যাত্রাবাড়ী কদমতলী", "DMA-BRD-005": "জনসন রোড",
           "DMA-MOT-012": "মতিঝিল বাণিজ্যিক এলাকা", "DMA-MDP-019": "মিরপুর-১২ পল্লবী"}
BN_CONF = {"high": "বেশি", "medium": "মাঝারি", "low": "কম"}
HYP_EN = {"physical_loss": "suspected physical loss", "billing_artifact": "likely billing/metering artifact (not a leak)",
          "demand_surge": "demand surge", "report_driven_unverified": "report-driven suspicion, unverified by SCADA",
          "stale_pressure_feed": "pressure feed stale", "no_significant_pattern": "no significant pattern"}


def build(item, t, h, r, i):
    day = (t or {}).get("day") or {}
    b = (t or {}).get("baseline") or {}
    lines, bn = [], []
    area = BN_AREA.get(item["dma_id"], item["dma_name"])
    hyps = [HYP_EN[x] for x in item["hypotheses"] if x in HYP_EN]
    lines.append(f"PRIORITY CASE: {item['dma_id']} | Rank #{item['rank']} | score {item['priority_score']:.0f}/100")
    lines.append("Pattern: " + " + ".join(p["label"] for p in item["patterns"]) if item["patterns"] else "Pattern: none above threshold")
    ev = []
    if t and t.get("available"):
        if abs(day.get("nf_uplift_pct", 0)) >= 5:
            ev.append(f"night flow {day['nf_uplift_pct']:+.0f}% vs {b.get('n_days')}d baseline")
        if day.get("billing_artifact", 0) < 0.5 and abs(day.get("loss_delta_kl", 0)) >= 5:
            ev.append(f"unbilled water {day['loss_delta_kl']:+.0f} kL/d vs baseline")
        if day.get("billing_artifact", 0) >= 0.5:
            ev.append(f"metered {day['cons_pct']:+.0f}% with inflow {day['inflow_pct']:+.1f}% (balance negative)")
        if day.get("demand_surge", 0) >= 0.5:
            ev.append(f"consumption {day['cons_pct']:+.0f}% and inflow {day['inflow_pct']:+.0f}% together (demand surge)")
    if r and r.get("n_reports_24h"):
        ev.append(f"{r['n_reports_24h']} reports / {r['n_unique']} unique in 24h")
    for w in (h or {}).get("work_orders", []):
        ev.append(f"{w['wo_id']} {w['status']} {w['age_days']:.0f}d")
    lines.append("Evidence: " + ("; ".join(ev) if ev else "no material deviation"))
    band = (i or {}).get("nrw_band_kl_day")
    sites = [s for s in (i or {}).get("critical_sites", []) if s["within_radius"]]
    imp = []
    if band and band["high"] >= 3:
        imp.append(f"NRW band {band['low']:.0f}-{band['high']:.0f} kL/day")
    if sites:
        imp.append(f"{sites[0]['site_type']} within {sites[0]['distance_m']} m ({sites[0]['name']})")
    lines.append("Impact: " + (", ".join(imp) if imp else "low"))
    if "physical_loss" in item["hypotheses"] and "demand_surge" in item["hypotheses"]:
        lines.append(f"Narrative: two causes at once. Higher demand explains the extra billed consumption, but "
                     f"{day.get('loss_delta_kl', 0):.0f} kL/d of unbilled water and night flow {day.get('nf_uplift_pct', 0):+.0f}% "
                     f"are NOT explained by demand. A leak is suspected on top of the surge.")
    lines.append(f"Assessment: {', '.join(hyps)}; confidence {item['confidence_band']} ({item['confidence']:.2f})")
    lines.append(f"Next step: {item['action_label']}")
    cav = [c["detail"] for c in item["conflicts"] if c["type"] in ("stale_data", "stale_metrics", "metrics_age", "post_repair")]
    if item.get("frozen"):
        cav.append(f"rank frozen at {item['frozen']['at'][11:16]}Z")
    if item["role_gaps"]:
        cav.append("roles unavailable: " + ", ".join(item["role_gaps"]))
    if item["ranker"].startswith("fallback"):
        cav.append("ML ranker unavailable, fallback weights used")
    lines.append("Caveat: " + ("; ".join(cav) if cav else "none"))

    # Bangla alert (bound to the same fields)
    if r and r.get("n_window"):
        bn.append(f"{area} এলাকায় গত {to_bn_digits(6)} ঘণ্টায় পানি সরবরাহ নিয়ে {to_bn_digits(r['n_window'])}টি অভিযোগ এসেছে"
                  + (f" (এর মধ্যে স্বতন্ত্র {to_bn_digits(r['n_unique'])}টি)" if r.get("n_duplicates") else "") + "।")
    if t and t.get("available") and day.get("nf_uplift_pct", 0) >= 5:
        bn.append(f"{item['dma_id']} এলাকায় রাতে পানির প্রবাহ স্বাভাবিকের চেয়ে {to_bn_digits(round(day['nf_uplift_pct']))}% বেশি।")
    if t and t.get("available") and day.get("demand_surge", 0) >= 0.5 and "physical_loss" in item["hypotheses"]:
        bn.append(f"একই সময়ে চাহিদাও বেড়েছে (ব্যবহার {to_bn_digits(round(day['cons_pct']))}% বেশি), তবে বিল-বহির্ভূত পানির বৃদ্ধি চাহিদা দিয়ে ব্যাখ্যা করা যায় না; তাই সম্ভাব্য লিক ও চাহিদা বৃদ্ধি দুটি কারণই একসাথে রয়েছে।")
    elif t and t.get("available") and day.get("demand_surge", 0) >= 0.5:
        bn.append(f"{item['dma_id']} এলাকায় চাহিদা বৃদ্ধির কারণে ব্যবহার ও সরবরাহ একসাথে বেড়েছে; রাতের প্রবাহ স্বাভাবিক।")
    if t and t.get("available") and day.get("billing_artifact", 0) >= 0.5:
        bn.append(f"{item['dma_id']} এলাকায় বিলিং ব্যাচের কারণে মিটারকৃত ব্যবহার হঠাৎ বেড়েছে, কিন্তু সরবরাহ অপরিবর্তিত; এটি সম্ভবত তথ্যগত ত্রুটি, লিক নয়।")
    elif "report_driven_unverified" in item["hypotheses"]:
        bn.append(f"তবে {item['dma_id']} এলাকার মিটার ও রাতের প্রবাহের তথ্য স্বাভাবিক আছে।")
    feed = (h or {}).get("feed", {})
    if feed.get("status") in ("stale", "offline") and feed.get("minutes_since_live") is not None:
        bn.append(f"পানির চাপ মাপার সেন্সর থেকে তথ্য আসতে {to_bn_digits(feed['minutes_since_live'])} মিনিট দেরি হচ্ছে।")
    if not bn:
        bn.append(f"{area} ({item['dma_id']}) এলাকায় এই মুহূর্তে উল্লেখযোগ্য অস্বাভাবিকতা দেখা যাচ্ছে না।")
    bn.append(f"এই মূল্যায়নের ওপর আস্থা {BN_CONF[item['confidence_band']]}।")
    bn.append(f"পরবর্তী নিরাপদ পদক্ষেপ হলো {ACTIONS[item['action']]['bn']}।")
    return {"card": lines, "text_en": "\n".join(lines), "text_bn": " ".join(bn),
            "generated_by": "template-v1 (bound to stored evidence fields; no free-text generation)"}
