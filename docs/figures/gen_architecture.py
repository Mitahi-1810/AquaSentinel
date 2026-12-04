"""Generates the AquaSentinel architecture diagram as SVG (rendered to PNG/PDF by Chrome)."""
from html import escape as E

W, H = 2000, 1420
FONT = "/Users/mitahi1810/NSU NeuraHack Final/app/static/fonts"
C = {  # stroke, fill, title, chip
    "src": ("#94a3b8", "#f8fafc", "#0f172a", "#e2e8f0"),
    "ing": ("#3b82f6", "#eff6ff", "#1e3a8a", "#dbeafe"),
    "role": ("#10b981", "#ecfdf5", "#064e3b", "#d1fae5"),
    "fus": ("#f59e0b", "#fffbeb", "#78350f", "#fef3c7"),
    "app": ("#6366f1", "#eef2ff", "#312e81", "#e0e7ff"),
    "ops": ("#8b5cf6", "#f5f3ff", "#4c1d95", "#ede9fe"),
    "obs": ("#64748b", "#ffffff", "#0f172a", "#f1f5f9"),
    "red": ("#ef4444", "#fef2f2", "#7f1d1d", "#fee2e2"),
}
out = []
a = out.append


def box(x, y, w, h, kind, title, lines=(), chip=None, mono=None, num=None, tsize=16):
    s, f, t, c = C[kind]
    a(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{f}" stroke="{s}" stroke-width="1.6" filter="url(#sh)"/>')
    tx = x + 16
    if num:
        a(f'<circle cx="{x+26}" cy="{y+26}" r="13" fill="{s}"/><text x="{x+26}" y="{y+31}" text-anchor="middle" class="n">{num}</text>')
        tx = x + 48
    a(f'<text x="{tx}" y="{y+31}" class="t" fill="{t}" font-size="{tsize}">{E(title)}</text>')
    if chip:
        cw = 7.2 * len(chip) + 16
        a(f'<rect x="{x+w-cw-12}" y="{y+14}" width="{cw}" height="22" rx="11" fill="{c}"/><text x="{x+w-cw/2-12}" y="{y+29}" text-anchor="middle" class="chip" fill="{t}">{E(chip)}</text>')
    yy = y + 56
    for ln in lines:
        a(f'<text x="{x+16}" y="{yy}" class="s">{E(ln)}</text>')
        yy += 19
    if mono:
        for ln in ([mono] if isinstance(mono, str) else mono):
            a(f'<text x="{x+16}" y="{yy+4}" class="m" fill="{s}">{E(ln)}</text>')
            yy += 18
    return yy


def arrow(d, kind="flow"):
    cls = {"flow": "ar", "fb": "arf", "obs": "aro", "human": "arh"}[kind]
    a(f'<path d="{d}" class="{cls}"/>')


def lane(x, w, label, sub):
    a(f'<text x="{x}" y="150" class="lane">{E(label)}</text><text x="{x}" y="170" class="lsub">{E(sub)}</text>')


a(f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">
<defs>
<style>
@font-face{{font-family:"Inter";src:url("file://{FONT}/inter.woff2") format("woff2");font-weight:300 800}}
@font-face{{font-family:"Inter Tight";src:url("file://{FONT}/inter-tight.woff2") format("woff2");font-weight:500 800}}
text{{font-family:Inter,-apple-system,Helvetica,Arial,sans-serif}}
.t{{font-family:"Inter Tight",Inter,sans-serif;font-weight:700;letter-spacing:-.01em}}
.s{{font-size:12.6px;fill:#334155}}
.m{{font-family:ui-monospace,Menlo,monospace;font-size:11.6px;font-weight:600}}
.n{{font-size:13px;font-weight:800;fill:#fff}}
.chip{{font-size:11px;font-weight:700}}
.lane{{font-size:13px;font-weight:800;letter-spacing:.12em;fill:#475569}}
.lsub{{font-size:12px;fill:#94a3b8}}
.ar{{stroke:#475569;stroke-width:2;fill:none;marker-end:url(#ah)}}
.arh{{stroke:#6366f1;stroke-width:2;fill:none;marker-end:url(#ahh)}}
.arf{{stroke:#8b5cf6;stroke-width:2.2;fill:none;stroke-dasharray:7 5;marker-end:url(#ahf)}}
.aro{{stroke:#94a3b8;stroke-width:1.5;fill:none;stroke-dasharray:3 5;marker-end:url(#aho)}}
</style>
<filter id="sh" x="-5%" y="-5%" width="110%" height="120%"><feDropShadow dx="0" dy="2" stdDeviation="3" flood-color="#0f172a" flood-opacity=".07"/></filter>
<marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0L10,5L0,10z" fill="#475569"/></marker>
<marker id="ahh" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0L10,5L0,10z" fill="#6366f1"/></marker>
<marker id="ahf" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0L10,5L0,10z" fill="#8b5cf6"/></marker>
<marker id="aho" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0,0L10,5L0,10z" fill="#94a3b8"/></marker>
<linearGradient id="hdr" x1="0" x2="1"><stop offset="0" stop-color="#0f172a"/><stop offset=".55" stop-color="#1e3a8a"/><stop offset="1" stop-color="#0e7490"/></linearGradient>
</defs>
<rect width="{W}" height="{H}" fill="#ffffff"/>
<rect x="0" y="0" width="{W}" height="104" fill="url(#hdr)"/>
<text x="40" y="50" font-family="Inter Tight,Inter,sans-serif" font-size="32" font-weight="800" fill="#fff" letter-spacing="-.02em">AquaSentinel · system architecture</text>
<text x="40" y="80" font-size="15.5" fill="#cbd5e1">Water-loss and leak prioritization command platform for Dhaka WASA · ingest → 4 intelligence roles → fusion → a person decides → field → learning · CPU-only</text>
''')
# legend
lx = 1430
for i, (cls, lbl) in enumerate([("ar", "data flow"), ("arh", "human action"), ("arf", "learning feedback")]):
    yy = 22 + i * 19
    a(f'<path d="M{lx} {yy} H{lx+44}" class="{cls}"/><text x="{lx+54}" y="{yy+4}" font-size="12.5" fill="#e2e8f0">{lbl}</text>')
a(f'<text x="1640" y="26" font-size="12.5" fill="#e2e8f0">① to ⑦  path of one record</text>')
a(f'<text x="1640" y="45" font-size="12.5" fill="#e2e8f0">FastAPI · SQLite WAL · LightGBM</text>')
a(f'<text x="1640" y="64" font-size="12.5" fill="#e2e8f0">scipy HiGHS MILP · Leaflet/OSM</text>')
a(f'<text x="1640" y="83" font-size="12.5" fill="#e2e8f0">Prometheus · Grafana · Docker/k8s</text>')

# lanes
lane(40, 250, "1 · SOURCES", "synthetic Data_Pack + generated")
lane(330, 300, "2 · INGEST GATEWAY", "validate · redact · store")
lane(670, 400, "3 · INTELLIGENCE ROLES", "isolated, each can fail alone")
lane(1110, 370, "4 · FUSION + DECISION", "readable policy, versioned")
lane(1520, 440, "5 · DELIVERY + PEOPLE", "a person approves every trip")

# ---- 1 sources
src = [
    ("DMA meter metrics", ["night flow kL/h · inflow · metered", "SCADA / AMR export, daily"], "dma_metrics"),
    ("Pressure telemetry", ["pressure events · sensor heartbeats", "status + last_live_at per DMA"], "pressure_feed_status"),
    ("Billing batches", ["cycle-end consumption spikes", "artifact: metered ↑, inflow flat"], "billing_batch flag"),
    ("Work-order system", ["open WOs, age, SLA hours", "closure updates merged by wo_id"], "work_order_update"),
    ("Citizen channels", ["app · call centre · social · ward booth", "Bangla · English · Banglish"], "citizen_reports"),
    ("Reference data", ["DMA master · GeoJSON · critical sites", "crews + shifts · landmark gazetteer"], "6 entities"),
]
for i, (t, ls, m) in enumerate(src):
    y = 190 + i * 128
    box(40, y, 250, 116, "src", t, ls, mono=m, tsize=15)
    arrow(f"M290 {y+58} H310 V{min(max(y+58,250),330)} H328" if False else f"M290 {y+58} H310")
a('<path d="M310 248 V888" stroke="#475569" stroke-width="2" fill="none"/>')
arrow("M310 262 H328")
a('<text x="40" y="975" font-size="12" fill="#64748b">Entry: REST API · CLI · var/inbox file watcher</text>')
a('<text x="40" y="993" font-size="12" fill="#64748b">All values synthetic; no real customer PII</text>')

# ---- 2 ingest
box(330, 190, 300, 120, "ing", "Entry points", ["POST /api/ingest/{entity}  (CSV, JSON)", "POST /api/ingest-json/{kind}", "python -m app.cli ingest · inbox watcher"], chip="①", tsize=15)
box(330, 326, 300, 196, "ing", "Schema validation", ["JSON Schema 2020-12 per entity", "strict UTC · DMA foreign key · 5 MB cap", "quirks: 'null' strings, pipe flags,", "flag-only overlays, mislabelled language", "bad rows rejected with a reason,", "good rows in the same file still load"], mono="→ ingest_rejects (6/6 caught)", tsize=15)
box(330, 538, 300, 104, "red", "PII redaction at the door", ["BD phone (Latin + Bangla digits), email", "→ [PHONE] / [EMAIL] before storage"], mono="regex · also on every log line", tsize=15)
box(330, 658, 300, 102, "ing", "History generator", ["35 days × 8 DMAs, seed 2026", "weekday factors · AR(1) noise"], mono="source = 'generated' (280 rows)", tsize=15)
box(330, 776, 300, 150, "ing", "SQLite (WAL)", ["dma_metrics · citizen_reports · work_orders", "pressure · sensor_status · cases", "audit_log · prediction_log · events"], mono=["data_version bumps on every write"], tsize=15)
for y1, y2 in [(310, 326), (522, 538), (642, 658), (760, 776)]:
    arrow(f"M480 {y1} V{y2-2}")
arrow("M630 851 H644 V223 H668")

# ---- 3 roles
box(670, 190, 400, 66, "role", "Consistent snapshot per data_version", [], chip="②", tsize=15)
a('<text x="686" y="243" class="s">one in-memory view per run · no half-written data</text>')
roles = [
    ("Temporal / NRW anomaly", ["robust 28-day baseline per DMA (median/MAD)", "CUSUM · Theil-Sen trend · Isolation Forest", "attribution: leak vs billing vs demand"], "→ uplift %, z-scores, pattern, freshness"),
    ("Hydraulic / stress", ["pressure vs demand · feed staleness", "work-order age vs SLA", "learned logistic weights (sim-trained)"], "→ stress score, stale/offline flags"),
    ("Citizen reports NLP", ["language re-detection (script + Banglish)", "symptoms + negation · gazetteer → DMA", "TF-IDF + time dedup · echo detection"], "→ unique people, symptoms, cluster"),
    ("Impact ranker", ["LightGBM P(loss), 4,000 sim episodes", "NRW band kL/d · critical sites ≤ 400 m", "population · SLA urgency · OOD check"], "→ P(loss), impact, kL/d band"),
]
for i, (t, ls, m) in enumerate(roles):
    y = 272 + i * 166
    box(670, y, 400, 152, "role", t, ls, mono=m, num="③ ④ ⑤ ⑥".split()[0] if False else str(i + 1), tsize=15)
    arrow(f"M1070 {y+76} H1090")
a('<path d="M1090 348 V846" stroke="#475569" stroke-width="2" fill="none"/>')
arrow("M1090 300 H1108")
a('<path d="M1090 348 V300" stroke="#475569" stroke-width="2" fill="none"/>')

# ---- 4 fusion
box(1110, 190, 370, 300, "fus", "Fusion policy  fusion-policy-1.4", [
    "score = Σ weight × factor (weights on screen)",
    "conflict rules, e.g. reports ↑ + meters flat",
    "    → verify first, cap confidence",
    "billing artifact → desk review, not a crew",
    "stale / offline feed → freeze rank at last",
    "    good score + timestamp, cap confidence",
    "role missing → fuse the rest, show the gap",
    "model down → fallback ranker + review",
    "emits: score · factors · confidence ·",
    "    review_required · safe next step only",
    "degraded mode is per district, not global",
    "policy + model version on every item",
    "→ ranked queue · evidence · next step",
], chip="③", tsize=15)
box(1110, 506, 370, 116, "fus", "Water economics (IWA)", ["water balance · indicative ILI · UARL", "cost of waiting = excess kL/d × Tk 25/kL", "people-equivalent = kL ÷ 150 L"], tsize=15)
box(1110, 638, 370, 96, "fus", "Explainer EN + বাংলা", ["template bound to stored fields only", "no LLM, no invented readings"], tsize=15)
box(1110, 750, 370, 104, "fus", "Crew optimizer (MILP)", ["scipy HiGHS · crew type, shift, job limits", "proposal only; never dispatches"], tsize=15)
box(1110, 870, 370, 66, "fus", "Result cache + snapshot file", [], tsize=14)
a('<text x="1126" y="922" class="s">key (data_version, faults) · read-only fallback if DB down</text>')
for y in (564, 686, 802):
    arrow(f"M1480 {y} H1500")
a('<path d="M1500 260 V802" stroke="#475569" stroke-width="2" fill="none"/>')
arrow("M1480 260 H1518")

# ---- 5 delivery
box(1520, 190, 440, 132, "app", "API + live stream", ["FastAPI REST · /api/queue · /api/dma/{id}", "SSE /api/stream (Last-Event-ID resume,", "polling fallback behind proxies)"], chip="④", mono="X-Policy-Version on every response", tsize=15)
box(1520, 338, 440, 104, "red", "Permission layer", ["one role table, enforced by the API (403 +", "plain reason) and mirrored in the UI"], mono="crew lead: own crew's jobs only", tsize=15)
box(1520, 458, 440, 120, "app", "Operator console", ["story-first queue + evidence · Explain mode", "Leaflet map, OSM tiles via caching proxy", "live activity dock · Go live · Reset demo"], chip="⑤", tsize=15)
rw = 140
for i, (t, ls) in enumerate([("Coordinator", ["approves trips", "closes cases"]), ("NRW analyst", ["desk checks", "model + data"]), ("Crew lead", ["/field, Bangla", "accept → fix"])]):
    box(1520 + i * (rw + 10), 594, rw, 100, "app", t, ls, tsize=14)
box(1520, 710, 440, 126, "app", "Case state machine", ["new → assigned → acknowledged → in_progress", "→ resolved | escalated | false_positive → closed", "owner · sent to · next step · status"], chip="⑥", mono="audit_log: who, role, when · CSV export", tsize=15)
box(1520, 852, 440, 84, "red", "Never automated", [], tsize=15)
a('<text x="1536" y="904" class="s">dispatch · billing changes · valve control · theft verdicts</text>')
a('<text x="1536" y="923" class="s">low confidence needs a person to tick "reviewed"</text>')
arrow("M1740 322 V336")
arrow("M1740 442 V456")
arrow("M1740 578 V592", "human")
arrow("M1740 694 V708", "human")

# ---- model ops band
a('<rect x="40" y="1010" width="1920" height="176" rx="18" fill="#faf7ff" stroke="#c4b5fd" stroke-width="1.4"/>')
a('<text x="62" y="1042" class="lane" fill="#6d28d9">⑦ · LEARNING LOOP  (the system around the prediction)</text>')
steps = [("Prediction log", ["every score with the", "exact inputs seen"]), ("Out-of-range check", ["inputs vs training", "feature ranges"]),
         ("Field outcome", ["crew result on a", "closed case = label"]), ("Train challenger", ["LightGBM, sim +", "field (weight 25)"]),
         ("Promotion gate", ["AUC · recall · false", "alarms · taka value"]), ("Person promotes", ["audited; never", "automatic"]), ("One-click rollback", ["previous model", "restored"])]
sw, gap = 248, 22
for i, (t, ls) in enumerate(steps):
    x = 62 + i * (sw + gap)
    box(x, 1060, sw, 104, "ops", t, ls, tsize=15)
    if i < len(steps) - 1:
        arrow(f"M{x+sw} 1112 H{x+sw+gap-2}", "fb")
arrow("M1960 772 H1985 V1112 H1952", "fb") if False else None
arrow("M1740 836 V850", "flow") if False else None
# feedback: cases -> field outcome ; promote -> impact role
arrow("M1960 773 H1982 V1000 H722 V1058", "fb")
a('<text x="1300" y="994" font-size="12.5" font-weight="700" fill="#6d28d9">crew result on a closed case becomes a training label</text>')
arrow("M1536 1058 V1050 H658 V846 H668", "fb")
a('<text x="900" y="1046" font-size="12.5" font-weight="700" fill="#6d28d9">promoted model goes back into the Impact ranker</text>')
a('<text x="420" y="1040" font-size="12.5" font-weight="700" fill="#6d28d9" text-anchor="start"> </text>')

# ---- observability band
a('<rect x="40" y="1210" width="1920" height="176" rx="18" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.4"/>')
a('<text x="62" y="1242" class="lane">OBSERVABILITY · RESILIENCE · DEPLOYMENT</text>')
obs = [("/health · /ready", ["per-role status, ingest,", "degraded DMAs (503 if DB down)"]),
       ("/metrics → Prometheus", ["role latency + up, fusion,", "ingest rows, case moves :9090"]),
       ("Grafana :3000", ["12 auto-provisioned panels", "anonymous viewer"]),
       ("JSON logs", ["fusion · case · ingest · fault", "events, PII-redacted"]),
       ("Fault switches", ["model / DB / any role down", "live, from the System tab"]),
       ("Load test", ["/api/queue 1,938 rps @ c=10", "p95 3.8 ms · 0 errors"]),
       ("docker compose up", ["app :8000 · prometheus · grafana", "non-root · k8s kustomize too"])]
for i, (t, ls) in enumerate(obs):
    x = 62 + i * (sw + gap)
    box(x, 1260, sw, 104, "obs", t, ls, tsize=15)
for x in (480, 870, 1295, 1740):
    arrow(f"M{x} 1188 V1206", "obs") if False else None
a('<text x="40" y="1408" font-size="12" fill="#94a3b8">Synthetic data only · on-premises: no cloud AI calls, fonts bundled, map tiles proxied and cached by the server · 39 automated tests · github.com/Mitahi-1810/AquaSentinel</text>')
a("</svg>")
open("/Users/mitahi1810/NSU NeuraHack Final/docs/figures/architecture.svg", "w").write("\n".join(out))
print("ok")
