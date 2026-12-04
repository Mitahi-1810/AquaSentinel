// AquaSentinel operator UI: dependency-free so it works offline at the venue.
const S = { queue: null, sel: null, detail: null, tab: "command", system: null, cases: [], auditFor: null };
const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (n, d = 0) => (n === null || n === undefined ? "–" : Number(n).toFixed(d));
const actor = () => { const [role, name] = $("#actorSel").value.split("|"); return { role, name }; };
const FACTOR_LABEL = { loss_likelihood: "Loss likelihood", impact: "Impact", citizen_signal: "Citizen signal", hydraulic_stress: "Hydraulic stress", urgency: "SLA / WO urgency" };
const HYP = { physical_loss: "possible leak", billing_artifact: "billing error, not a leak", demand_surge: "hot-weather demand", report_driven_unverified: "complaints only, check first", stale_pressure_feed: "sensor silent", no_significant_pattern: "nothing unusual" };
const SURE_TXT = { high: "very sure", medium: "fairly sure", low: "not sure" };
const STATUS_TXT = { new: "Open, nobody sent yet", assigned: "Crew sent, waiting for them to accept", acknowledged: "Crew accepted", in_progress: "Crew working on site",
  escalated: "Help requested", resolved: "Work finished", false_positive: "Not a leak", closed: "Closed" };
const ME = { role: "coordinator", name: "", can: [], why_not: {} };
const can = (a) => ME.can.includes(a);

async function api(path, opts = {}) {
  const a = actor();
  const headers = { "X-Actor": a.name, "X-Actor-Role": a.role, ...(opts.body && !(opts.body instanceof FormData) ? { "Content-Type": "application/json" } : {}) };
  const r = await fetch(path, { ...opts, headers: { ...headers, ...(opts.headers || {}) } });
  const txt = await r.text();
  let data; try { data = JSON.parse(txt); } catch { data = txt; }
  if (!r.ok) throw Object.assign(new Error((data && (data.error || data.detail)) || r.statusText), { status: r.status, data });
  return data;
}
function toast(msg, bad) { document.querySelectorAll(".toast").forEach((x) => x.remove()); const t = document.createElement("div"); t.className = "toast " + (bad ? "bad" : ""); t.innerHTML = msg; document.body.appendChild(t); setTimeout(() => t.remove(), 4500); }

// ------------------------------------------------------------------ tabs
document.querySelectorAll(".tabs button").forEach((b) => b.onclick = () => {
  document.querySelectorAll(".tabs button").forEach((x) => x.classList.toggle("active", x === b));
  document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x.id === "tab-" + b.dataset.tab));
  S.tab = b.dataset.tab; refreshTab();
});
const savedActor = localStorage.getItem("actor");
if (savedActor && [...$("#actorSel").options].some((o) => o.value === savedActor)) $("#actorSel").value = savedActor;
$("#actorSel").onchange = async () => {
  localStorage.setItem("actor", $("#actorSel").value);
  await applyRole(true); if (S.sel) loadDetail(S.sel);
  toast(`You are now: <b>${esc(ME.label)}</b>${ME.crew_id ? " · " + esc($("#actorSel").selectedOptions[0].textContent.split("· ")[1] || "") : ""}. The screen shows what this role needs.`);
};

// ------------------------------------------------------------------ top bar
function renderTop(q) {
  const asof = new Date(q.as_of);
  const local = new Date(asof.getTime() + 6 * 3600e3).toISOString().slice(11, 16);
  $("#clock").innerHTML = `Readings to ${local}`; $("#clock").title = `Latest reading in the console: ${q.as_of.slice(0, 10)} ${local} Dhaka time (${q.as_of} UTC)`;
  const mode = q.mode || "normal";
  $("#modeBadge").className = "badge " + mode; $("#modeBadge").textContent = mode.replace(/_/g, " ").toUpperCase();
  const rs = q.role_status || {};
  const names = { temporal: "Temporal", hydraulic: "Hydraulic", reports: "Reports NLP", impact: "Impact", loss_model: "Loss model" };
  $("#roleHealth").innerHTML = Object.entries(names).map(([k, n]) => `<span class="pill ${rs[k] === "ok" ? "ok" : "down"}" title="${esc(rs[k])}">${n}</span>`).join("") +
    `<span class="pill plain" title="model ${esc(q.model_version)}">${esc(q.policy_version)}</span>`;
  const msgs = [];
  if (q.cached) msgs.push(["red", q.notice]);
  if (q.global_ingest_status && q.global_ingest_status !== "ok") msgs.push(["", `Ingest status: ${q.global_ingest_status.toUpperCase()}. Degraded DMAs: ${(q.degraded_dmas || []).join(", ")}. Their confidence is capped and their ranks are frozen at the last live timestamp.`]);
  if (rs.loss_model && rs.loss_model !== "ok") msgs.push(["", "Loss model unavailable: FALLBACK ranker in use (fixed weights). Every item needs human review."]);
  Object.entries(rs).filter(([k, v]) => k !== "loss_model" && v !== "ok").forEach(([k]) => msgs.push(["", `Role down: ${k}. Remaining roles are fused and the gap is shown on each item.`]));
  const b = $("#banner");
  if (msgs.length) { b.className = "banner " + (msgs.some((m) => m[0] === "red") ? "red" : ""); b.innerHTML = msgs.map((m) => esc(m[1])).join("<br>"); }
  else b.className = "banner hidden";
}

// ------------------------------------------------------------------ KPIs
const tk = (n) => (n == null ? "–" : "Tk " + Math.round(n).toLocaleString("en-IN"));
const kl = (n) => (n == null ? "–" : Math.round(n).toLocaleString("en-IN"));
function renderKpis(q) {
  const c = q.city || {}, items = q.items || [];
  const live = items.filter((i) => !i.handled), top = live[0], review = live.filter((i) => i.needs_check ?? i.review_required).length;
  const nDone = items.length - live.length;
  const waitTk = live.reduce((a, i) => a + (((i.economics || {}).event || {}).cost_of_waiting_tk_day || 0), 0);
  const degraded = (q.degraded_dmas || []).length;
  const bad = q.mode && q.mode !== "normal";
  $("#hero").classList.toggle("degraded", !!bad);
  const local = q.as_of ? new Date(new Date(q.as_of).getTime() + 6 * 3600e3).toISOString().slice(11, 16) : "";
  $("#heroEyebrow").textContent = `Dhaka network · ${items.length} districts · data as of ${local} Dhaka time`;
  if (q.cached) {
    $("#heroH").innerHTML = `The database is down. <span class="soft">You are looking at the last good ranking, read-only.</span>`;
  } else if (waitTk > 0 && top) {
    $("#heroH").innerHTML = `Leaks are costing ${tk(waitTk)} a day. <span class="soft">Start with ${esc(top.dma_name)}.</span>`;
  } else if (nDone && (!top || !waitTk)) {
    $("#heroH").innerHTML = `No active leaks right now. <span class="soft">${nDone} handled tonight; new readings will confirm the fixes.</span>`;
  } else if (top) {
    $("#heroH").innerHTML = `No active loss event. <span class="soft">${esc(top.dma_name)} is still worth a look.</span>`;
  }
  $("#heroLead").textContent = top ? `${(top.plain || {}).do || top.action_label}`.replace(/\.$/, "") + `. ${degraded ? `${degraded} district${degraded > 1 ? "s are" : " is"} running on late data, so ${degraded > 1 ? "their" : "its"} confidence is capped.` : `It ranks first with ${top.confidence_band} confidence.`} The system proposes; a person approves every dispatch.` : "";
  $("#kpis").innerHTML = `
    <div class="kpi"><div class="k">Cost of waiting</div><div class="v">${tk(waitTk)}<small>/ day</small></div><div class="s">${nDone ? `${nDone} district${nDone > 1 ? "s" : ""} handled, waiting for new readings` : `${c.active_events ?? 0} active loss event${c.active_events === 1 ? "" : "s"}, at production cost`}</div></div>
    <div class="kpi"><div class="k">Water lost to active events</div><div class="v">${kl(c.event_excess_kl_day)}<small>kL / day</small></div><div class="s">above each district's own baseline</div></div>
    <div class="kpi"><div class="k">Enough water for</div><div class="v">${kl(c.people_equivalent)}<small>people</small></div><div class="s">at 150 litres per person per day</div></div>
    <div class="kpi"><div class="k">Non-revenue water</div><div class="v">${c.nrw_pct ?? "–"}<small>%</small></div><div class="s">${kl(c.nrw_kl_day)} of ${kl(c.system_input_kl_day)} kL/day not billed</div></div>
    <div class="kpi"><div class="k">Unclear, check first</div><div class="v">${review}<small>of ${items.length}</small></div><div class="s">${degraded ? `${degraded} with late or missing data` : review ? "with the NRW analyst; no crew goes until they check" : "nothing waiting for a desk check"}</div></div>`;
}

// ------------------------------------------------------------------ queue
function chipsFor(it) {
  const c = it.hypotheses.filter((h) => h !== "no_significant_pattern" && h !== "stale_pressure_feed").map((h) => `<span class="chip">${esc(HYP[h] || h)}</span>`);
  if (it.review_required) c.push(`<span class="chip review" title="${esc((it.plain || {}).check || "")}">check before sending</span>`);
  if (it.frozen) c.push(`<span class="chip frozen" title="No new data since ${esc(it.frozen.at || "")}">on hold, no new data</span>`);
  if (["stale", "offline"].includes(it.feed_status)) c.push(`<span class="chip stale">sensor ${it.feed_status === "offline" ? "offline" : "silent"}</span>`);
  if ((it.ood || []).length) c.push(`<span class="chip ood" title="Inputs outside the range the model was trained on: ${esc(it.ood.join(", "))}">unusual reading</span>`);
  if (it.case) c.push(`<span class="chip case" title="${esc(it.case.case_id)}${it.case.owner ? " · " + esc(it.case.owner) : ""}">${esc(STATUS_TXT[it.case.status] || it.case.status)}</span>`);
  return c.join("");
}
const RES_TXT = { leak_repaired: "leak found and fixed", leak_found_needs_excavation: "leak found, digging needed", leak_confirmed: "leak confirmed",
  no_fault_found: "no leak found", meter_or_billing_issue: "meter or billing problem", billing_artifact_confirmed: "billing error, not a leak", false_positive: "not a leak" };
function renderQueue(q) {
  const active = q.items.filter((it) => !it.handled), done = q.items.filter((it) => it.handled);
  $("#queueMeta").textContent = `${active.length} to look at${done.length ? ` · ${done.length} done` : ""}`;
  const prev = S.prevScore; S.prevScore = Object.fromEntries(q.items.map((it) => [it.dma_id, Math.round(it.priority_score)]));
  const card = (it) => {
    const was = prev && prev[it.dma_id], now = Math.round(it.priority_score);
    const delta = was != null && was !== now ? now - was : 0;
    const total = it.factors.reduce((a, f) => a + f.points, 0) || 1;
    const ev = (it.economics || {}).event || {};
    return `<div class="qcard ${S.sel === it.dma_id ? "sel" : ""} ${delta ? "bump" : ""}" data-dma="${esc(it.dma_id)}">
      <div class="qtop"><span class="rank">${it.rank}</span><div><div class="qname">${esc(it.dma_name)}</div><div class="qsub">${esc(it.dma_id)}</div></div>
      <span class="score" title="priority score out of 100">${delta ? `<span class="delta ${delta > 0 ? "up" : "down"}">${delta > 0 ? "▲" : "▼"}${Math.abs(delta)}</span>` : ""}${fmt(it.priority_score)}</span></div>
      <div class="qaction">${esc((it.plain || {}).do || it.action_label)}</div>
      <div class="chips"><span class="conf ${it.confidence_band}" title="confidence ${fmt(it.confidence, 2)}">${SURE_TXT[it.confidence_band]}</span>${ev.cost_of_waiting_tk_day ? `<span class="chip money">${tk(ev.cost_of_waiting_tk_day)}/day</span>` : ""}${chipsFor(it)}</div>
      <div class="fbar" title="ranking factors">${it.factors.map((f) => `<div class="f-${f.factor}" style="width:${(100 * f.points) / Math.max(total, 1)}%"></div>`).join("")}</div>
    </div>`;
  };
  const doneCard = (it) => `<div class="qcard done ${S.sel === it.dma_id ? "sel" : ""}" data-dma="${esc(it.dma_id)}">
      <div class="qtop"><span class="tick">✓</span><div><div class="qname">${esc(it.dma_name)}</div>
      <div class="qsub">${esc(RES_TXT[it.handled.resolution] || (it.handled.status === "closed" ? "case closed" : "handled"))} · ${esc(it.handled.case_id)}</div></div></div></div>`;
  $("#queueList").innerHTML = (active.length ? active.map(card).join("") : `<div class="allclear small"><b>Nothing left to look at.</b> Every district with a signal has been handled.</div>`) +
    (done.length ? `<details class="donebox" ${S.doneOpen ? "open" : ""}><summary>Done <span class="muted">${done.length} · back in the queue if new readings still show a problem</span></summary>${done.map(doneCard).join("")}</details>` : "");
  const db = $("#queueList .donebox"); if (db) db.ontoggle = () => { S.doneOpen = db.open; };
  document.querySelectorAll(".qcard").forEach((el) => el.onclick = () => selectDma(el.dataset.dma));
}

// ------------------------------------------------------------------ sparkline
function spark(series, key, base, label, color) {
  if (!series || !series.length) return "";
  const W = 420, H = 100, P = 22;
  const vals = series.map((s) => s[key]).concat(base != null ? [base] : []);
  const mn = Math.min(...vals), mx = Math.max(...vals), rng = mx - mn || 1;
  const x = (i) => P + (i * (W - 2 * P)) / Math.max(series.length - 1, 1), y = (v) => H - 14 - ((v - mn) / rng) * (H - 28);
  const path = series.map((s, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(s[key]).toFixed(1)}`).join("");
  const pts = series.map((s, i) => `<circle cx="${x(i)}" cy="${y(s[key])}" r="2.6" fill="${s.generated ? "#fff" : color}" stroke="${color}" stroke-width="1.2"><title>${esc(s.ts.slice(0, 10))}: ${fmt(s[key], 1)}${s.generated ? " (generated history)" : ""} ${esc((s.flags || []).join("|"))}</title></circle>`).join("");
  const bl = base != null ? `<line x1="${P}" x2="${W - P}" y1="${y(base)}" y2="${y(base)}" stroke="#98a2b3" stroke-dasharray="4 3"/><text x="${W - P}" y="${y(base) - 3}" fill="#667085" font-size="9" text-anchor="end">baseline ${fmt(base, 1)}</text>` : "";
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%"><text x="${P}" y="11" fill="#344054" font-size="10" font-weight="600">${esc(label)}</text>${bl}<path d="${path}" fill="none" stroke="${color}" stroke-width="1.6"/>${pts}
    <text x="${P}" y="${H - 2}" fill="#98a2b3" font-size="9">${esc(series[0].ts.slice(5, 10))}</text><text x="${W - P}" y="${H - 2}" fill="#98a2b3" font-size="9" text-anchor="end">${esc(series[series.length - 1].ts.slice(5, 10))}</text></svg>`;
}

// ------------------------------------------------------------------ detail
let detailRequest = 0;
async function loadDetail(dma) {
  if (S.sel !== dma) return;
  const request = ++detailRequest;
  if (S.detail?.item.dma_id !== dma) {
    S.detail = null;
    $("#detail").textContent = `Loading evidence for ${dma}…`;
  }
  try {
    const detail = await api(`/api/dma/${dma}`);
    if (request !== detailRequest || S.sel !== dma) return;
    S.detail = detail;
    renderDetail();
  } catch (e) {
    if (request !== detailRequest || S.sel !== dma) return;
    S.detail = null;
    $("#detail").innerHTML = `<div class="empty bad">${esc(e.message)}</div>`;
  }
}
function roleTile(name, title, r, scoreKey, lines) {
  if (!r) return `<div class="role down"><h4>${title}<span class="bad">down</span></h4><div class="small bad">Unavailable. Fused without it; the gap is shown.</div></div>`;
  const sc = r[scoreKey] ?? r.score;
  return `<div class="role"><h4>${title}<span class="num">${fmt(sc, 2)} <span class="muted small" title="role confidence">· ${fmt(r.confidence, 2)}</span></span></h4>
    <div class="meter"><div style="width:${Math.min(100, (sc || 0) * 100)}%"></div></div><ul>${lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ul></div>`;
}
function econStrip(e) {
  if (!e) return `<div class="callout">Water economics unavailable for this district (temporal role has no usable history).</div>`;
  const ev = e.event, bal = e.balance, iwa = e.iwa;
  const days = ev.crew_shift_payback_h ? (ev.crew_shift_payback_h / 24) : null;
  return `<div class="econ" data-x="Water economics · IWA water balance, cost of waiting">
    <div><div class="k">Cost of waiting</div><div class="v">${ev.cost_of_waiting_tk_day ? tk(ev.cost_of_waiting_tk_day) : "Tk 0"}</div><div class="s">per day, ${kl(ev.excess_kl_day)} kL above baseline${ev.stale_inputs ? " (stale inputs)" : ""}</div></div>
    <div><div class="k">Lost so far</div><div class="v">${kl(ev.lost_so_far_kl)} kL</div><div class="s">${ev.days_running ? `${ev.days_running} day${ev.days_running > 1 ? "s" : ""} running · ${tk(ev.lost_so_far_tk)}` : "no event running"}</div></div>
    <div><div class="k">Daily water for</div><div class="v">${kl(ev.people_equivalent)}</div><div class="s">people, at 150 L each</div></div>
    <div><div class="k">Non-revenue water</div><div class="v">${bal.nrw_pct ?? "–"}%</div><div class="s" title="${esc(bal.basis)}">${kl(bal.nrw_kl)} of ${kl(bal.system_input_kl)} kL/day not billed</div></div>
    <div title="${esc(iwa.band_meaning || "")}"><div class="k">IWA leakage index</div><div class="v">${iwa.ili_max != null ? "≤ " + iwa.ili_max : "–"} <span class="small muted">band ${esc(iwa.band || "–")}</span></div><div class="s" title="${esc(iwa.validity_notes.join("; "))}">${iwa.indicative ? "indicative, below the formula's calibrated range" : "UARL " + iwa.uarl_kl_day + " kL/d"}</div></div>
  </div>${days ? `<div class="callout">At this loss rate a crew shift (Tk 12,000, assumed) pays for itself in about ${days < 1 ? Math.round(days * 24) + " hours" : days.toFixed(1) + " days"}. Dhaka is supply-constrained, so every kilolitre lost is also a kilolitre some household did not get.</div>` : ""}`;
}
function renderDetail() {
  const d = S.detail, it = d.item, R = d.roles, t = R.temporal, h = R.hydraulic, rp = R.reports, im = R.impact;
  const tl = t && t.available ? [...(t.patterns || []).flatMap((p) => p.evidence), ...(t.caveats || [])].slice(0, 6) : ["insufficient history"];
  const hl = h ? [...(h.evidence || []), ...(h.caveats || [])].slice(0, 6) : [];
  const rl = rp ? (rp.evidence.length ? rp.evidence : ["no recent reports"]) : [];
  const il = im ? [im.loss_probability != null ? `P(physical loss) = ${fmt(im.loss_probability, 3)} (LightGBM)` : "model unavailable: fallback weights",
    ...(im.model_top_factors || []).map((f) => `${f.feature}: ${f.contribution > 0 ? "+" : ""}${f.contribution}`),
    im.nrw_band_kl_day ? `loss band ${fmt(im.nrw_band_kl_day.low)}–${fmt(im.nrw_band_kl_day.high)} kL/d` : "",
    ...(im.critical_sites || []).filter((s) => s.within_radius).map((s) => `${s.site_type} ${s.name} at ${s.distance_m} m`),
    ...(im.ood_features || []).map((o) => `${o.feature} = ${o.value} is outside the training range ${o.train_range[0]}–${o.train_range[1]}: treat P(loss) with care`)].filter(Boolean) : [];
  const caseObj = (d.cases || []).find((c) => c.status !== "closed");
  const maxPts = Math.max(...it.factors.map((f) => f.weight * 100));
  const C = { nf: "#2f6bff", loss: "#e8930c" };
  const P = it.plain || {};
  $("#detail").innerHTML = `
    <div class="dhead">
      <div class="grow"><div class="kv">Rank ${it.rank} · ${esc(it.dma_id)} · zone ${esc(it.zone_code)}</div><h2>${esc(it.dma_name)}</h2>
        <div class="chips" style="margin-left:0">${chipsFor(it)}</div></div>
      <div><div class="kv">Priority</div><div class="bigscore">${fmt(it.priority_score)}<span class="muted small"> / 100</span></div></div>
      <div><div class="kv">How sure</div><span class="conf ${it.confidence_band}" style="font-size:13px;padding:4px 10px" title="confidence ${fmt(it.confidence, 2)}">${SURE_TXT[it.confidence_band]}</span>
        <div class="small muted" style="margin-top:6px;max-width:220px">${it.confidence_caps.length ? "Lowered because: " + esc(it.confidence_caps.join(" · ").replace(/_/g, " ")) : ""}</div></div>
    </div>
    <div class="decision" data-x="The story in plain words · what, why, what to do">
      <div class="kv">What's happening</div>
      <div class="act">${esc(P.gist || "")}</div>
      ${P.facts && P.facts.length ? `<ul class="task-f">${P.facts.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>` : ""}
      <div class="task-do"><span>Next step</span>${esc(P.do || it.action_label)}</div>
      ${it.review_required ? `<div class="chip review" style="margin-top:10px;white-space:normal">${esc(P.check || "Check before sending anyone.")}</div>` : `<div class="small muted" style="margin-top:8px">Nothing is sent until the coordinator approves it.</div>`}
    </div>
    ${econStrip(it.economics)}
    <h3>Case ${caseObj ? `<span class="muted small">${esc(caseObj.case_id)}</span>` : ""}</h3>${caseBox(caseObj, it)}
    <h3>বাংলা সতর্কবার্তা <span class="muted small">the message the field crew gets</span> <button class="btn sm ghost" onclick="navigator.clipboard.writeText(S.detail.item.explanation.text_bn);toast('Copied')">Copy</button></h3>
    <div class="bn" data-x="Bangla alert for field staff">${esc(it.explanation.text_bn)}</div>
    <details class="evidence" ${ME.role === "nrw_analyst" ? "open" : ""}><summary>Show the evidence <span class="muted">how the system decided, for analysts and judges</span></summary>
    <h3>Decision brief <span class="muted small">the format the brief asks for</span></h3><div class="card">${esc(it.explanation.text_en)}</div>
    <div class="grid2">
      <div data-x="Fusion · weight × signal = points"><h3>Why it ranks here</h3>${it.factors.map((f) => `<div class="factor"><span>${FACTOR_LABEL[f.factor]}</span><div class="meter"><div class="f-${f.factor}" style="width:${(100 * f.points) / maxPts}%"></div></div><span class="small muted num" style="white-space:nowrap">${fmt(f.value, 2)}×${f.weight} = <b style="color:var(--ink)">${fmt(f.points, 1)}</b></span></div>`).join("")}</div>
      <div data-x="Competing hypotheses · loss vs billing vs demand"><h3>Other explanations considered</h3>${it.alternatives.map((a) => `<div class="alt"><span>${esc(a.hypothesis)}</span><div class="meter"><div style="width:${a.support * 100}%;background:var(--vio)"></div></div><span class="small muted num">${fmt(a.support, 2)}</span></div>`).join("")}</div>
    </div>
    <h3>Four intelligence roles, fused</h3>
    <div class="grid4" data-x="Four roles, each scored on its own, then fused">
      ${roleTile("temporal", "Temporal anomaly", t && t.available ? t : (t ? { ...t, score: 0 } : null), "score", tl)}
      ${roleTile("hydraulic", "Hydraulic stress", h, "score", hl)}
      ${roleTile("reports", "Citizen reports", rp, "score", rl)}
      ${roleTile("impact", "Impact and loss model", im, "impact_score", il)}
    </div>
    <h3>Where the signals disagree</h3>
    ${it.conflicts.length ? it.conflicts.map((c) => `<div class="conflict"><b>${esc(c.type.replace(/_/g, " "))}</b>: ${esc(c.detail)}<br><span class="res">Resolution: ${esc(c.resolution)}</span></div>`).join("") : `<div class="small muted">The roles agree.</div>`}
    ${it.role_gaps.length ? `<div class="conflict"><b>role gap</b>: ${esc(it.role_gaps.join(", "))} unavailable<br><span class="res">Resolution: fused the remaining roles, cut confidence, review required</span></div>` : ""}
    <div class="grid2">
      <div><h3>Signals against this district's own baseline</h3>${t && t.series ? spark(t.series, "nf", t.baseline && t.baseline.nf_median, "Night flow, kL/h (hollow points are generated history)", C.nf) + spark(t.series, "loss", t.baseline && t.baseline.loss_median, "Unbilled water = inflow − metered, kL/day", C.loss) : `<div class="small muted">No series.</div>`}</div>
      <div><h3>What people still decide</h3><ul class="small" style="padding-left:18px;color:var(--ink2);line-height:1.7">${it.human_decisions.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
    </div>
    <h3>Reports mapped here <span class="muted small">${d.reports.length}</span></h3>${reportsTable(d.reports, true)}
    </details>
  `;
  wireCaseButtons(caseObj, it);
}

// ------------------------------------------------------------------ cases
const NEXT = { new: ["assigned", "escalated", "false_positive"], assigned: ["acknowledged", "assigned", "escalated"], acknowledged: ["in_progress", "escalated"],
  in_progress: ["resolved", "escalated"], escalated: ["assigned", "in_progress", "resolved"], resolved: ["closed", "in_progress"], false_positive: ["closed"], closed: [] };
const LABEL = { assigned: "Send a crew", acknowledged: "Accept job", in_progress: "Start work", resolved: "Mark done", escalated: "Ask for help", false_positive: "Not a leak", closed: "Close case" };
function whyNot(action, c) {
  if (!can(action)) return ME.why_not[action] || "Not for this role.";
  if (ME.role === "crew_lead" && ["case.acknowledged", "case.in_progress", "case.resolved", "case.escalated"].includes(action) && (!c || (c.assigned_to || "").toUpperCase() !== ME.crew_id)) return "This job belongs to another crew. You can only update your own crew's jobs.";
  return "";
}
function caseBox(c, it) {
  if (!c) { const w = whyNot("case.open"); return `<div class="row"><span class="muted small">No case yet for this district.</span><button class="btn primary" id="openCase" ${w ? `disabled title="${esc(w)}"` : ""}>Open a case</button>${w ? `<span class="small muted">${esc(w)}</span>` : ""}</div>`; }
  const btns = (NEXT[c.status] || []).map((s) => { const w = whyNot("case." + s, c);
    return `<button class="btn sm ${s === "escalated" ? "warn" : s === "false_positive" ? "red" : s === "closed" || s === "resolved" ? "green" : s === "assigned" ? "primary" : "ghost"}" data-to="${s}" ${w ? `disabled title="${esc(w)}"` : ""}>${LABEL[s]}</button>`; });
  const blocked = (NEXT[c.status] || []).map((s) => whyNot("case." + s, c)).filter(Boolean);
  return `<div class="card casecard">
    <div class="casegrid"><div><span>Status</span><b>${esc(STATUS_TXT[c.status] || c.status)}</b></div><div><span>Crew</span><b>${esc(c.assigned_to || "nobody yet")}</b></div><div><span>Owner</span><b>${esc(c.owner || "nobody yet")}</b></div><div><span>Next step</span><b>${esc(c.next_step || (it.plain || {}).do || it.action_label)}</b></div></div>
    ${c.resolution ? `<div class="small" style="margin-top:6px">Result: <b>${esc(c.resolution.replace(/_/g, " "))}</b></div>` : ""}
    <div class="row">${btns.join("")}<button class="btn sm ghost" data-audit="${esc(c.case_id)}">Who did what</button></div>
    ${blocked.length ? `<div class="small muted">${esc([...new Set(blocked)].join(" "))}</div>` : ""}</div>`;
}
function wireCaseButtons(c, it) {
  const oc = $("#openCase");
  if (oc) oc.onclick = async () => { try { const r = await api("/api/cases", { method: "POST", body: JSON.stringify({ dma_id: it.dma_id }) }); toast(`Opened ${r.case_id}`); await refresh(); loadDetail(it.dma_id); } catch (e) { toast(esc(e.message), true); } };
  document.querySelectorAll("#detail [data-to]").forEach((b) => b.onclick = () => transitionDialog(c, it, b.dataset.to));
  document.querySelectorAll("[data-audit]").forEach((b) => b.onclick = () => { S.auditFor = b.dataset.audit; document.querySelector('[data-tab="cases"]').click(); });
}
function transitionDialog(c, it, to) {
  const plan = (S.queue.dispatch_plan || {}).assignments || [];
  const prop = plan.find((p) => p.dma_id === it.dma_id);
  const crews = ((S.queue.dispatch_plan || {}).crews || []);
  const needAssign = to === "assigned";
  $("#modalC").innerHTML = `<h3>${esc(c.case_id)}: ${esc(c.status)} → ${esc(to)}</h3>
    <div class="small muted">Acting as ${esc(actor().name)} (${esc(actor().role)}). This is written to the audit trail.</div>
    ${needAssign ? `<label>Assign to crew or person</label><select id="mAssign" style="width:100%">${crews.map((cr) => `<option value="${esc(cr.crew_id)}|${esc(cr.assignee_role || "")}" ${prop && prop.crew_id === cr.crew_id ? "selected" : ""}>${esc(cr.crew_id)} · ${esc(cr.crew_name)} · ${esc(cr.status)}${cr.usable ? "" : " (not available now)"}</option>`).join("")}</select>
      ${prop ? `<div class="small ok">Optimizer proposal: ${esc(prop.crew_id)} (${esc(prop.match)} match)</div>` : `<div class="small warn-t">Optimizer has no available crew for this item; assignment is your call.</div>`}<br>` : ""}
    <label>Next step</label><input id="mNext" style="width:100%" value="${esc(c.next_step || it.action_label)}"><br>
    ${["resolved", "closed", "false_positive"].includes(to) ? `<label>Resolution</label><input id="mRes" style="width:100%" placeholder="e.g. leak_repaired / no_fault_found / billing_artifact_confirmed"><br>` : ""}
    <label>Note</label><textarea id="mNote" style="width:100%" rows="2"></textarea>
    ${needAssign && it.review_required ? `<label class="chk warn-t"><input type="checkbox" id="mConfirm"> I reviewed the evidence (item is REVIEW REQUIRED: ${esc(it.review_reasons.join("; "))})</label>` : ""}
    <div class="row"><button class="btn" id="mGo">Confirm</button><button class="btn ghost" id="mCancel">Cancel</button></div>`;
  $("#modal").classList.remove("hidden");
  $("#mCancel").onclick = () => $("#modal").classList.add("hidden");
  $("#mGo").onclick = async () => {
    const body = { to_status: to, next_step: $("#mNext").value, note: $("#mNote").value || null };
    if (needAssign) { const [cid, role] = $("#mAssign").value.split("|"); body.assigned_to = cid; body.sent_to = role || cid; body.owner = actor().name; body.confirm_review = !!($("#mConfirm") && $("#mConfirm").checked); }
    if ($("#mRes")) body.resolution = $("#mRes").value || null;
    try { await api(`/api/cases/${c.case_id}/transition`, { method: "POST", body: JSON.stringify(body) }); $("#modal").classList.add("hidden"); toast(`${c.case_id} → ${to}`); await refresh(); loadDetail(it.dma_id); }
    catch (e) { toast(`<b>Blocked:</b> ${esc(e.message)}`, true); }
  };
}
// plain words for codes that come from the data pack
const dname = (id) => ((S.queue && S.queue.items.find((x) => x.dma_id === id)) || {}).dma_name || id || "–";
const dhaka = (ts, withDate) => { if (!ts) return "–"; const d = new Date(new Date(ts).getTime() + 6 * 3600e3).toISOString(); return (withDate ? d.slice(5, 10).split("-").reverse().join("/") + " " : "") + d.slice(11, 16); };
const PEOPLE = { crew_lead_night: "night crew lead", crew_lead_day: "day crew lead", zone_engineer_mirpur: "Mirpur zone engineer", zone_engineer: "zone engineer",
  meter_audit_team: "meter audit team", nrw_analyst: "NRW analyst", coordinator: "coordinator", crew_lead: "crew lead", system: "system" };
const plainWho = (x) => PEOPLE[x] || (x || "").replace(/_/g, " ");
const CREW_TYPE = { acoustic_survey: "Listening survey", excavation_repair: "Dig and repair", pressure_survey: "Pressure survey", meter_audit: "Meter check" };
const CREW_STATUS = { available: "Free", busy: "On a job", off_shift: "Off shift" };
const CHANNEL = { social: "Social media", app: "WASA app", call_center: "Call centre", sms: "SMS", whatsapp: "WhatsApp", ward_booth: "Ward booth" };
const LANGN = { bn: "Bangla", en: "English", mixed: "Banglish", banglish: "Banglish" };
const METHOD = (m) => /hint/.test(m || "") ? "named in the report" : /gps/.test(m || "") ? "from GPS" : /gazetteer|landmark/.test(m || "") ? "from a landmark" : (m || "").replace(/_/g, " ");
const AUDIT_ACT = { created: "opened the case", imported_status: "copied the status from the work-order system", transition: "moved the case" };
async function renderCases() {
  const cs = await api("/api/cases");
  $("#casesTable").innerHTML = cs.length ? `<table><tr><th>District</th><th>Status</th><th>Who has it</th><th>Next step</th><th>Work order</th><th></th></tr>${cs.map((c) => `<tr><td><b>${esc(dname(c.dma_id))}</b><br><span class="small muted">${esc(c.case_id)} · ${esc(c.dma_id)}</span></td><td><span class="chip ${c.status === "closed" ? "case" : c.status === "new" ? "" : c.status === "escalated" ? "review" : "money"}">${esc(STATUS_TXT[c.status] || c.status)}</span>${c.resolution ? `<br><span class="small muted">${esc(RES_TXT[c.resolution] || c.resolution.replace(/_/g, " "))}</span>` : ""}</td><td>${esc(/^CREW-/i.test(c.assigned_to || "") ? c.assigned_to : plainWho(c.assigned_to || c.sent_to) || "nobody yet")}${c.owner ? `<br><span class="small muted">owner: ${esc(plainWho(c.owner))}</span>` : ""}</td><td class="small">${esc(c.next_step || "")}</td><td>${esc(c.wo_id || "–")}</td><td><button class="btn sm ghost" data-a="${esc(c.case_id)}" title="Show every step on this case">History</button></td></tr>`).join("")}</table>` : `<div class="allclear">No cases yet. A case opens when someone acts on a district.</div>`;
  document.querySelectorAll("[data-a]").forEach((b) => b.onclick = () => { S.auditFor = b.dataset.a; renderAudit(); });
  renderAudit();
}
async function renderAudit() {
  const rows = S.auditFor ? await api(`/api/cases/${S.auditFor}/audit`) : await api("/api/audit?limit=80");
  $("#auditFor").innerHTML = S.auditFor ? `${esc(S.auditFor)} only · <a href="#" id="auditAll">show all</a>` : "every case, newest first";
  if ($("#auditAll")) $("#auditAll").onclick = (e) => { e.preventDefault(); S.auditFor = null; renderAudit(); };
  const who = (r) => r.actor_role === "system" ? "System (data import)" : `${r.actor} · ${plainWho(r.actor_role)}`;
  $("#auditList").innerHTML = rows.length ? `<div class="timeline">${rows.map((r) => `<div class="tl"><div class="t" title="${esc(r.ts)} UTC">${esc(dhaka(r.ts, true))} Dhaka · ${esc(who(r))}</div>
    ${esc(r.entity_id)}: ${esc(AUDIT_ACT[r.action] || r.action.replace(/_/g, " "))}${r.to_status && r.action !== "created" ? ` <b>→ ${esc(STATUS_TXT[r.to_status] || r.to_status)}</b>` : ""}
    <div class="small muted">${esc(Object.entries(r.details || {}).filter(([k, v]) => v !== null && v !== "" && v !== false && !["wo_status"].includes(k)).map(([k, v]) => `${k.replace(/_/g, " ").replace("wo id", "work order").replace("assignee role", "with")}: ${typeof v === "object" ? JSON.stringify(v) : plainWho(String(v)).replace(/_/g, " ")}`).join(" · "))}</div></div>`).join("")}</div>` : `<div class="small muted">Nothing recorded yet.</div>`;
}

// ------------------------------------------------------------------ reports
function reportsTable(rows, compact) {
  if (!rows.length) return `<div class="small muted">No reports yet.</div>`;
  const L = (x) => LANGN[x] || x;
  return `<table><tr><th>When (Dhaka)</th><th>From</th><th>What they said</th><th>Language</th><th>Problem</th>${compact ? "" : "<th>District</th>"}<th>Counted?</th></tr>${rows.map((a) => `<tr class="${a.dup_of ? "dup" : ""}">
    <td class="small">${esc(dhaka(a.ts, true))}<br><span class="muted">${esc(a.report_id)}</span></td><td class="small">${esc(CHANNEL[a.channel] || a.channel)}</td><td>${esc(a.text)}</td>
    <td class="small">${esc(L(a.language_detected || a.language))}${a.language_mislabelled ? `<br><span class="warn-t" title="${esc(a.language_reason)}">tagged ${esc(L(a.language))}, fixed</span>` : ""}</td>
    <td class="small">${esc(a.symptoms.map((x) => x.replace(/_/g, " ")).join(", ") || "–")}${a.negated && a.negated.length ? `<br><span class="muted">says not: ${esc(a.negated.join(", ").replace(/_/g, " "))}</span>` : ""}</td>
    ${compact ? "" : `<td class="small">${a.dma_id ? esc(dname(a.dma_id)) : '<span class="warn-t">not placed yet</span>'}<br><span class="muted">${esc(METHOD(a.location.method))}</span>${a.location.needs_review ? `<br><span class="warn-t">a person should check</span>` : ""}</td>`}
    <td class="small">${a.dup_of ? `<span class="muted">No, repeat of ${esc(a.dup_of.toUpperCase())}</span>` : "Yes"}</td></tr>`).join("")}</table>`;
}
async function renderReports() {
  const d = await api("/api/reports");
  $("#reportsTable").innerHTML = reportsTable(d.reports.slice().reverse(), false);
  $("#reportsReview").innerHTML = d.needs_review.length ? `<table><tr><th>ID</th><th>Text</th><th>Reason</th></tr>${d.needs_review.map((r) => `<tr><td>${esc(r.report_id)}</td><td>${esc(r.text)}</td><td class="small">${esc((r.location || {}).notes || "")}${esc(((r.location || {}).candidates || []).join(", "))}</td></tr>`).join("")}</table>` : `<div class="small muted">No ambiguous reports right now. Text such as "Mirpur" alone would be flagged here instead of being guessed.</div>`;
}

// ------------------------------------------------------------------ dispatch
function dispatchHTML(p, full) {
  const a = p.assignments.map((x, i) => `<div class="conflict go"><b>${i + 1}. ${esc(x.crew_name)} → ${esc(dname(x.dma_id))}</b> <span class="small muted">rank #${x.rank} · ${x.match === "exact" ? "the right kind of crew" : "nearest suitable crew"}</span><br><span class="small">${esc(x.action)}</span><br><span class="small warn-t">Waiting for the coordinator to approve${x.review_required ? ", after a person checks it" : ""}. Approve it from "Tonight".</span></div>`).join("") || `<div class="small muted">No trips proposed right now.</div>`;
  const d = p.deferred.map((x) => `<div class="small">${esc(dname(x.dma_id))}: <span class="muted">${esc(x.reason)}</span></div>`).join("");
  const k = p.desk_reviews.map((x) => `<div class="small">${esc(dname(x.dma_id))} → ${esc(plainWho(x.assignee))}: <span class="muted">${esc(x.action)}</span></div>`).join("");
  return a + (d ? `<h3>Waiting for a free crew</h3>${d}` : "") + (k ? `<h3>Checked at a desk, no crew needed</h3>${k}` : "") + `<div class="callout small muted">Worked out by an optimizer (${esc(p.solver)}) that matches crew type, shift and job limits to the ranking. It only suggests; a person approves.</div>`;
}
function renderDispatch() {
  const p = S.queue.dispatch_plan;
  $("#crewsTable").innerHTML = `<table><tr><th>Crew</th><th>Does</th><th>Reports to</th><th>Shift (Dhaka)</th><th>Right now</th><th>Jobs per shift</th></tr>${p.crews.map((c) => `<tr><td><b>${esc(c.crew_name)}</b><br><span class="small muted">${esc(c.crew_id)}</span></td><td>${esc(CREW_TYPE[c.crew_type] || c.crew_type)}</td><td class="small">${esc(plainWho(c.assignee_role))}</td><td class="small">${esc(dhaka(c.shift_start))}–${esc(dhaka(c.shift_end))}</td><td class="${c.usable ? "ok" : "muted"}">${c.usable ? "<b>Free to send</b>" : esc(CREW_STATUS[c.status] || c.status)}</td><td>${c.max_jobs_per_shift}</td></tr>`).join("")}</table>`;
  $("#dispatchFull").innerHTML = dispatchHTML(p, true);
}

// ------------------------------------------------------------------ map (Leaflet, basemap tiles cached by the app at /tiles)
const M = { map: null, groups: {}, data: null, fitted: false, lastSel: null, on: { areas: true, sites: true, reports: true, crews: true } };
const BAND = { high: "#10a37f", medium: "#e8930c", low: "#ef4444" };
const SITE_LETTER = { hospital: "H", clinic: "C", school: "S" };
function prio(score) { // light blue to deep blue to red as priority rises
  const t = Math.max(0, Math.min(1, score / 100));
  const stops = [[0, [214, 226, 255]], [0.45, [47, 107, 255]], [1, [229, 57, 53]]];
  let i = 0; while (i < stops.length - 2 && t > stops[i + 1][0]) i++;
  const [t0, c0] = stops[i], [t1, c1] = stops[i + 1], k = (t - t0) / (t1 - t0);
  return `rgb(${c0.map((v, j) => Math.round(v + (c1[j] - v) * k)).join(",")})`;
}
function selectDma(id) { S.sel = id; renderQueue(S.queue); loadDetail(id); if (M.data) drawMap(); }
function initMap() {
  if (M.map || !window.L) return;
  M.map = L.map("map", { zoomControl: false, attributionControl: true, minZoom: 10, maxZoom: 18, zoomSnap: 1 }).setView([23.78, 90.39], 12);
  L.control.zoom({ position: "bottomright" }).addTo(M.map);
  new ResizeObserver(() => M.map.invalidateSize({ animate: false })).observe($("#map"));
  const zc = () => { $("#map").classList.toggle("zfar", M.map.getZoom() < 14 && !isFull()); $("#map").classList.toggle("zcity", M.map.getZoom() < 14); };
  M.map.on("zoomend", zc); M.zc = zc; zc();
  M.map.attributionControl.setPrefix('<a href="https://leafletjs.com">Leaflet</a>');
  L.tileLayer("/tiles/{z}/{x}/{y}.png", { maxZoom: 18, attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors', className: "basetiles" }).addTo(M.map);
  ["areas", "ring", "routes", "sites", "reports", "crews", "badges"].forEach((g) => M.groups[g] = L.layerGroup().addTo(M.map));
  document.querySelectorAll("#mapLayers button").forEach((b) => b.onclick = () => {
    const k = b.dataset.layer; M.on[k] = !M.on[k]; b.classList.toggle("on", M.on[k]); drawMap();
  });
  fetch("/tiles/12/3021/1755.png").then((r) => { if (r.headers.get("X-Tile") === "offline") $("#mapOffline").classList.remove("hidden"); }).catch(() => {});
}
$("#mapExpand").onclick = () => toggleMapFull();
function toggleMapFull(force) {
  const p = $("#mapPanel"), on = force ?? !p.classList.contains("full");
  p.classList.toggle("full", on); $("#mapExpand").textContent = on ? "Close" : "Expand"; if (M.zc) M.zc();
  setTimeout(() => { if (!M.map) return; M.map.invalidateSize({ animate: false }); focusView(false); }, 60);
}
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && $("#mapPanel").classList.contains("full")) toggleMapFull(false); });
async function renderMap() {
  initMap(); if (!M.map) return;
  const data = await api("/api/map"), raw = JSON.stringify(data);
  if (raw === M.raw) return;
  M.raw = raw; M.data = data; drawMap();
}
const isFull = () => $("#mapPanel").classList.contains("full");
function focusView(animate) {
  const m = M.data; if (!M.map || !m) return;
  M.map.stop(); M.map.invalidateSize({ animate: false });
  const sd = m.dmas.find((d) => d.dma_id === S.sel);
  if (isFull() || !sd) {
    M.map.fitBounds(L.latLngBounds(m.dmas.map((d) => [d.centroid_lat, d.centroid_lon])).pad(0.1), { animate: false });
    $("#mapNote").textContent = `All ${m.dmas.length} districts`;
  } else {
    if (animate) M.map.flyTo([sd.centroid_lat, sd.centroid_lon], 15, { duration: 0.7 }); else M.map.setView([sd.centroid_lat, sd.centroid_lon], 15, { animate: false });
    $("#mapNote").textContent = `Around ${sd.name}`;
  }
}
function dmaTip(d, rc) {
  return `<div class="mtip"><div class="mt-h">${d.rank}. ${esc(d.name)}</div><div class="mt-s">${esc(d.dma_id)} · priority <b>${fmt(d.score)}</b> · <span style="color:${BAND[d.band]}">${esc(d.band)} ${fmt(d.confidence, 2)}</span></div>
    <div class="mt-a">${esc(d.action)}</div>
    ${d.cost_tk_day ? `<div class="mt-m">${tk(d.cost_tk_day)} a day while it waits</div>` : ""}
    <div class="mt-s">${rc ? `${rc.unique} report${rc.unique === 1 ? "" : "s"} from different people${rc.total > rc.unique ? `, ${rc.total - rc.unique} echo${rc.total - rc.unique > 1 ? "es" : ""} ignored` : ""}` : "no citizen reports"}${d.critical_near.length ? ` · near ${esc(d.critical_near.join(", "))}` : ""}</div>
    ${d.review_required ? `<div class="mt-w">Review required before dispatch</div>` : ""}${["stale", "offline"].includes(d.feed) ? `<div class="mt-w">Feed ${esc(d.feed)}: rank frozen, confidence capped</div>` : ""}${d.ood.length ? `<div class="mt-o">Unfamiliar input: ${esc(d.ood.join(", "))}</div>` : ""}</div>`;
}
function drawMap() {
  const m = M.data; if (!M.map || !m) return;
  Object.values(M.groups).forEach((g) => g.clearLayers());
  const poly = Object.fromEntries(m.polygons.map((f) => [f.properties.dma_id, f]));
  const byId = Object.fromEntries(m.dmas.map((d) => [d.dma_id, d]));
  const tipOpt = { sticky: true, direction: "top", offset: [0, -8], className: "mtipwrap", opacity: 1 };
  m.dmas.slice().sort((a, b) => a.score - b.score).forEach((d) => {
    const sel = S.sel === d.dma_id, stale = ["stale", "offline"].includes(d.feed);
    const style = { color: sel ? "#0d0d0d" : d.handled ? "#8e8e93" : BAND[d.band], weight: sel ? 3 : 1.6, dashArray: stale ? "6 5" : null,
      fillColor: d.handled ? "#a1a1a6" : prio(d.score), fillOpacity: d.handled ? 0.12 : 0.16 + 0.42 * (d.score / 100) };
    const shape = poly[d.dma_id]
      ? L.geoJSON(poly[d.dma_id], { style: () => style })
      : L.circle([d.centroid_lat, d.centroid_lon], { radius: Math.max(380, Math.min(720, Math.sqrt(d.population_est) * 2.6)), ...style, fillOpacity: style.fillOpacity * 0.8 });
    shape.bindTooltip(dmaTip(d, m.report_counts[d.dma_id]) + `<div class="mt-f">${poly[d.dma_id] ? "Boundary from the data pack" : "Approximate area: no boundary in the data pack"}</div>`, tipOpt);
    shape.on("click", () => selectDma(d.dma_id));
    if (M.on.areas) M.groups.areas.addLayer(shape);
    const top = d.rank <= 3 && !d.handled;
    const icon = L.divIcon({ className: "mkwrap", iconSize: null,
      html: d.handled ? `<div class="mk done ${sel ? "sel" : ""}"><b>✓</b><span>${esc(d.dma_id.slice(4))}</span><em>done</em></div>` : `<div class="mk ${top ? "top" : ""} ${sel ? "sel" : ""}"><i style="background:${BAND[d.band]}"></i><b>${d.rank}</b><span>${esc(d.dma_id.slice(4))}</span><em>${fmt(d.score)}</em></div>` });
    const mk = L.marker([d.centroid_lat, d.centroid_lon], { icon, zIndexOffset: sel ? 2000 : 1000 - d.rank, riseOnHover: true })
      .bindTooltip(dmaTip(d, m.report_counts[d.dma_id]), tipOpt).on("click", () => selectDma(d.dma_id));
    M.groups.badges.addLayer(mk);
  });
  const sd = byId[S.sel];
  if (sd) {
    M.groups.ring.addLayer(L.circle([sd.centroid_lat, sd.centroid_lon], { radius: m.impact_radius_m, color: "#ec4899", weight: 1.4, dashArray: "3 5", fill: false, interactive: false }));
    M.groups.ring.addLayer(L.marker([sd.centroid_lat + m.impact_radius_m / 111320, sd.centroid_lon], { interactive: false,
      icon: L.divIcon({ className: "mkwrap", iconSize: null, html: `<div class="ringlbl">${m.impact_radius_m} m impact radius</div>` }) }));
    if (M.lastSel !== S.sel && M.fitted) { M.lastSel = S.sel; if (!isFull()) focusView(true); }
  }
  if (M.on.sites) m.sites.forEach((s) => M.groups.sites.addLayer(L.marker([s.lat, s.lon], { zIndexOffset: 500,
    icon: L.divIcon({ className: "mkwrap", iconSize: null, html: `<div class="site s-${esc(s.site_type)}">${SITE_LETTER[s.site_type] || "•"}</div>` }) })
    .bindTooltip(`<div class="mtip"><div class="mt-h">${esc(s.name)}</div><div class="mt-s">${esc(s.site_type)} in ${esc(s.dma_id)}. A loss within ${m.impact_radius_m} m raises the district's impact score.</div></div>`, tipOpt)));
  if (M.on.reports) m.reports.forEach((r) => M.groups.reports.addLayer(L.circleMarker([r.lat, r.lon], {
    radius: r.dup ? 4 : 5.5, color: "#7c5cff", weight: 1.6, fillColor: r.placed_by === "gps" ? "#7c5cff" : "#fff", fillOpacity: r.dup ? 0.25 : 0.9, opacity: r.dup ? 0.45 : 1 })
    .bindTooltip(`<div class="mtip"><div class="mt-h">${esc(r.report_id)} · ${esc(r.channel || "")}</div><div class="mt-q">${esc(r.text || "")}</div>
      <div class="mt-s">${esc((r.ts || "").slice(11, 16))} UTC · ${esc(r.symptoms.join(", ") || "no symptom found")}</div>
      <div class="mt-f">${r.placed_by === "gps" ? "Placed by GPS" : "No GPS: placed at the landmark it mentions"}${r.dup ? ` · echo of ${esc(r.dup_of)}, counted once` : ""}</div></div>`, tipOpt)));
  if (M.on.crews) {
    const crewById = Object.fromEntries(m.crews.map((c) => [c.crew_id, c]));
    m.routes.forEach((r) => { const c = crewById[r.crew_id], d = byId[r.dma_id]; if (!c || !d) return;
      M.groups.routes.addLayer(L.polyline([[c.lat, c.lon], [d.centroid_lat, d.centroid_lon]], { color: "#0d0d0d", weight: 1.8, dashArray: "2 6", lineCap: "round", opacity: 0.8 })
        .bindTooltip(`<div class="mtip"><div class="mt-h">Proposed: ${esc(c.crew_name)} → ${esc(d.name)}</div><div class="mt-s">Stop for rank ${r.rank}. ${esc(r.status)}${r.review_required ? " · review first" : ""}</div></div>`, tipOpt)); });
    m.crews.forEach((c) => M.groups.crews.addLayer(L.marker([c.lat, c.lon], { zIndexOffset: 400,
      icon: L.divIcon({ className: "mkwrap", iconSize: null, html: `<div class="crew ${c.usable ? "on" : ""}">${esc(c.crew_id.replace("CREW-", ""))}</div>` }) })
      .bindTooltip(`<div class="mtip"><div class="mt-h">${esc(c.crew_name)}</div><div class="mt-s">${esc((c.crew_type || "").replace(/_/g, " "))} · ${esc(c.status)}${c.usable ? " · on shift now" : ""}</div><div class="mt-f">Base shown at home zone ${esc(c.base_zone)} (approximate)</div></div>`, tipOpt)));
  }
  if (!M.fitted) { M.fitted = true; M.lastSel = S.sel; focusView(false); if (HASH.map === "full") toggleMapFull(true); }
}

// ------------------------------------------------------------------ ingest
async function renderIngest() {
  const [runs, rej] = await Promise.all([api("/api/ingest/runs"), api("/api/ingest/rejects")]);
  $("#runsTable").innerHTML = `<table><tr><th>Time</th><th>Source</th><th>Entity</th><th>OK</th><th>Rejected</th><th>Generated</th></tr>${runs.map((r) => `<tr><td class="small">${esc(r.ts.slice(11, 19))}</td><td class="small">${esc(r.source)}</td><td>${esc(r.entity)}</td><td class="ok">${r.accepted}</td><td class="${r.rejected ? "bad" : ""}">${r.rejected}</td><td>${r.generated || ""}</td></tr>`).join("")}</table>`;
  $("#rejectsTable").innerHTML = `<table><tr><th>Source</th><th>Row</th><th>Raw</th><th>Errors</th></tr>${rej.map((r) => `<tr><td class="small">${esc(r.source)}</td><td>${r.row_num}</td><td class="small mono">${esc(JSON.stringify(r.raw).slice(0, 140))}</td><td class="small bad">${esc(r.errors.join("; "))}</td></tr>`).join("")}</table>`;
}
$("#uploadForm").onsubmit = async (e) => {
  e.preventDefault(); const f = new FormData(e.target); const ent = f.get("entity"); const fd = new FormData(); fd.append("file", f.get("file"));
  try { const r = await api(`/api/ingest/${ent}`, { method: "POST", body: fd }); $("#uploadResult").textContent = JSON.stringify(r, null, 2); await refresh(); renderIngest(); }
  catch (err) { $("#uploadResult").textContent = err.message; }
};

// ------------------------------------------------------------------ system
async function renderSystem() {
  const [sc, sys, ev, ready] = await Promise.all([api("/api/scenarios"), api("/api/system"), api("/api/events?limit=25"), fetch("/ready").then((r) => r.json())]);
  $("#scenarioBtns").innerHTML = Object.entries(sc.scenarios).map(([k, v]) => `<div class="scen"><button class="btn sm primary" data-scen="${k}">Replay ${k}</button><div class="d"><b>${esc(v.name)}</b><br>${esc(v.expect)}</div>${sc.replayed.includes(k) ? '<span class="chip case">replayed</span>' : ""}</div>`).join("");
  document.querySelectorAll("[data-scen]").forEach((b) => b.onclick = async () => {
    b.disabled = true;
    try { const r = await api(`/api/scenarios/${b.dataset.scen}/replay`, { method: "POST" });
      $("#scenarioResult").textContent = `Scenario ${r.scenario}: ${r.name}\nas_of ${r.as_of}\n` + r.ingest.map((i) => `ingest ${i.entity || "json"}: ${i.accepted} accepted, ${i.rejected} rejected`).join("\n") + "\n\nRank changes:\n" +
        r.changes.map((c) => `${c.dma_id}: #${c.before.rank ?? "–"} → #${c.after.rank}  score ${c.before.score ?? "–"} → ${c.after.score}  conf ${c.before.band ?? "–"} → ${c.after.band}  [${c.after.hypotheses.join(", ")}] → ${c.after.action}`).join("\n");
      toast(`Scenario ${r.scenario} replayed`); await refresh(); renderSystem();
    } catch (e) { toast(esc(e.message), true); } finally { b.disabled = false; }
  });
  const CHK = { database: "Database", "role:temporal": "Night-flow watcher", "role:hydraulic": "Pressure watcher", "role:reports": "Complaint reader", "role:impact": "Impact ranker", "role:loss_model": "Leak model", ingest: "Data feeds" };
  $("#healthBox").innerHTML = `<div class="${ready.status === "ready" ? "ok" : "warn-t"}"><b>${ready.status === "ready" ? "Everything is working." : "Running with parts missing. The rest carries on."}</b></div>` +
    Object.entries(CHK).map(([k, n]) => { const v = (ready.checks || {})[k]; return v === undefined ? "" : `<div class="small">${v === "ok" ? "✓" : "✕"} ${n}${v === "ok" ? "" : `: <span class="warn-t">${esc(String(v))}</span>`}</div>`; }).join("") +
    ((ready.checks || {}).degraded_dmas || []).map((d) => `<div class="small warn-t">Old readings: ${esc(dname(d))}</div>`).join("");
  if (Date.now() - (S.faultAt || 0) > 3000) showFaults(sys.faults); // a redraw started before a click must not undo it
  $("#eventsBox").innerHTML = ev.map((e) => `<div>${esc(dhaka(e.ts))} ${e.kind === "fusion_decision" ? `ranked <b>${esc(dname(e.payload.dma_id))}</b> #${e.payload.rank}, priority ${Math.round(e.payload.score)}, ${esc(SURE_TXT[e.payload.confidence >= 0.75 ? "high" : e.payload.confidence >= 0.5 ? "medium" : "low"] || "")}` : `<b>${esc(e.kind.replace(/_/g, " "))}</b> ${esc(e.payload.scenario || "")}`}</div>`).join("") || `<div class="small muted">Nothing yet.</div>`;
}
// ------------------------------------------------------------------ evidence
const BNAME = { mnf_threshold: "Night-flow threshold (+20%)", cusum: "CUSUM change detection", temporal_role: "AquaSentinel temporal role",
  aquasentinel: "AquaSentinel model, single day", aquasentinel_confirmed: "AquaSentinel model, two-night rule" };
async function renderEvidence() {
  const [bm, sys] = await Promise.all([api("/api/benchmark").catch(() => null), api("/api/system")]);
  if (bm) {
    const R = bm.results, ours = R.aquasentinel_confirmed, rule = R.mnf_threshold;
    const seeds = Object.values(bm.robustness || {});
    const wins = seeds.filter((r) => r.aquasentinel_confirmed.recall > r.mnf_threshold.recall && r.aquasentinel_confirmed.false_alarm_rate < r.mnf_threshold.false_alarm_rate).length;
    const pct = (v) => (v * 100).toFixed(1) + "%";
    const row = (k) => { const r = R[k]; return `<div class="bench-row ${k === "aquasentinel_confirmed" ? "ours" : ""}"><div>${esc(BNAME[k] || k)}</div>
      <div class="cell"><div class="bar"><div style="width:${r.recall * 100}%"></div></div><span>${pct(r.recall)}</span></div>
      <div class="cell"><div class="bar"><div style="width:${(r.recall_by_size["small (4-12%)"] || 0) * 100}%"></div></div><span>${pct(r.recall_by_size["small (4-12%)"] || 0)}</span></div>
      <div class="cell"><div class="bar fa"><div style="width:${Math.min(100, r.false_alarm_rate * 100 / 0.6)}%"></div></div><span>${pct(r.false_alarm_rate)}</span></div>
      <div class="num" style="text-align:right">${tk(r.net_economic_score_tk)}</div></div>`; };
    $("#benchBox").innerHTML = `<div class="kpis cards" style="grid-template-columns:repeat(4,1fr)">
      <div class="kpi accent"><div class="k">Leaks found</div><div class="v">${pct(ours.recall)}</div><div class="s">vs ${pct(rule.recall)} for the night-flow threshold rule</div></div>
      <div class="kpi"><div class="k">Small leaks found (4–12%)</div><div class="v">${pct(ours.recall_by_size["small (4-12%)"])}</div><div class="s">vs ${pct(rule.recall_by_size["small (4-12%)"])}: the leaks rules miss</div></div>
      <div class="kpi"><div class="k">Wasted crew trips</div><div class="v">${pct(ours.false_alarm_rate)}</div><div class="s">of districts, vs ${pct(rule.false_alarm_rate)} for the rule</div></div>
      <div class="kpi"><div class="k">Net value, ${bm.episodes} districts</div><div class="v">+${Math.round((ours.net_economic_score_tk / rule.net_economic_score_tk - 1) * 100)}%</div><div class="s">${tk(ours.net_economic_score_tk)} vs ${tk(rule.net_economic_score_tk)}</div></div></div>
      <div class="panel"><div class="panel-h">Head to head <span class="muted">${bm.episodes} fresh simulated districts, seed ${bm.seed}, never used in training</span></div>
        <div class="bench-row head"><div>Detector</div><div>Leaks found within 7 days</div><div>Small leaks found</div><div>False alarm rate</div><div style="text-align:right">Net value</div></div>
        ${["mnf_threshold", "cusum", "temporal_role", "aquasentinel", "aquasentinel_confirmed"].map(row).join("")}
        <div class="callout">Net value follows the BattLeDIM 2020 benchmark idea: water saved by finding a leak early (leak rate × days before it would otherwise surface, at Tk ${bm.parameters.tk_per_kl}/kL) minus Tk ${bm.parameters.crew_shift_tk.toLocaleString("en-IN")} per wasted crew shift. The threshold rule was also tried at +10%, +15% and +30%; its best setting is the one shown. AquaSentinel beat it on both leaks found and false alarms in ${wins} of ${seeds.length} further random seeds. Our model is scored on metrics only, with pressure, work orders and reports switched off, so the comparison is like for like. Caveat: the test districts come from our own simulator, built to the data pack's signatures. A real utility would rerun this on its own labelled history.</div>
      </div>`;
  } else $("#benchBox").innerHTML = `<div class="panel">Benchmark not generated. Run <code>python -m app.benchmark</code>.</div>`;
  const [wb, oc] = await Promise.all([api("/api/report/water-balance"), api("/api/outcomes")]);
  const bandChip = (b) => `<span class="chip ${b === "A" ? "case" : b === "B" ? "" : b === "C" ? "review" : "stale"}">band ${esc(b || "–")}</span>`;
  $("#wbTable").innerHTML = `<table><tr><th>District</th><th class="num">System input kL/d</th><th class="num">Billed kL/d</th><th class="num">NRW kL/d</th><th class="num">NRW %</th><th class="num">UARL kL/d</th><th class="num">ILI (upper bound)</th><th class="num">Active loss kL/d</th><th class="num">Cost of waiting</th></tr>
    ${wb.rows.map((r) => `<tr><td><b>${esc(r.dma_name)}</b><br><span class="small muted">${esc(r.dma_id)}${r.basis.startsWith("baseline") ? " · billing day excluded" : ""}</span></td><td class="num">${kl(r.system_input_kl)}</td><td class="num">${kl(r.billed_metered_kl)}</td><td class="num">${kl(r.nrw_kl)}</td><td class="num">${r.nrw_pct ?? "–"}</td><td class="num">${r.uarl_kl_day ?? "–"}</td><td class="num">${r.ili_max ?? "–"} ${bandChip(r.ili_band)}</td><td class="num">${kl(r.active_event_excess_kl_day)}</td><td class="num">${r.cost_of_waiting_tk_day ? tk(r.cost_of_waiting_tk_day) : "–"}</td></tr>`).join("")}</table>
    <div class="callout">${wb.notes.map(esc).join(" ")}</div>`;
  $("#outcomesBox").innerHTML = oc.visits_with_outcome ? `<div class="kpis cards" style="grid-template-columns:repeat(4,1fr)">
      <div class="kpi"><div class="k">Visits with an outcome</div><div class="v">${oc.visits_with_outcome}</div></div>
      <div class="kpi"><div class="k">Leak found</div><div class="v">${oc.leak_found}</div></div>
      <div class="kpi"><div class="k">No leak</div><div class="v">${oc.no_leak}</div></div>
      <div class="kpi"><div class="k">Hit rate</div><div class="v">${oc.hit_rate != null ? Math.round(oc.hit_rate * 100) + "%" : "–"}</div></div></div>
    <table><tr><th>Case</th><th>District</th><th>Predicted at open</th><th>Crew found</th></tr>${oc.recent.map((r) => `<tr><td>${esc(r.case_id)}</td><td>${esc(r.dma_id)}</td><td class="small">${r.hypothesis ? `${esc(r.hypothesis.replace(/,/g, ", "))} · rank ${esc(r.rank_at_open ?? "–")} · confidence ${esc(r.confidence ?? "–")}` : "imported from a work order"}</td><td><b>${esc((r.resolution || "").replace(/_/g, " "))}</b></td></tr>`).join("")}</table>
    <div class="callout">${esc(oc.note)}</div>` : `<div class="small muted">No field outcomes yet. Resolve a case from the field view and it appears here. ${esc(oc.note)}</div>`;
  const mm = sys.model_metrics;
  $("#modelBox").innerHTML = mm ? `<table><tr><th>Metric</th><th class="num">Value</th></tr><tr><td>ROC-AUC, 5-fold out-of-fold</td><td class="num"><b>${mm.cv_auc}</b></td></tr><tr><td>PR-AUC</td><td class="num">${mm.cv_pr_auc}</td></tr><tr><td>Brier score</td><td class="num">${mm.cv_brier}</td></tr><tr><td>Night-flow z-score alone (baseline)</td><td class="num">${mm.baseline_nf_z_only_auc}</td></tr><tr><td>Training episodes</td><td class="num">${mm.n_episodes}</td></tr></table>
    <h3>Mean P(loss) by condition</h3><table><tr><th>Condition</th><th class="num">Mean P(loss)</th><th class="num">Accuracy at 0.5</th></tr>${Object.entries(mm.per_kind).map(([k, v]) => `<tr><td>${esc(k.replace(/_/g, " "))}</td><td class="num">${v.mean_p_loss}</td><td class="num">${v["accuracy@0.5"]}</td></tr>`).join("")}</table>
    <div class="callout">Top features by gain: ${Object.entries(sys.model_feature_importance || {}).slice(0, 6).map(([k]) => esc(k)).join(", ")}. Data-quality flags are deliberately not model features: an early version learned to use them as a shortcut, and we removed them.</div>` : "Model unavailable.";
  const a = (S.queue && S.queue.city && S.queue.city.assumptions) || {};
  $("#econMethod").innerHTML = `<table>
    <tr><td>Non-revenue water</td><td>System input − billed metered consumption, per district per day (IWA water balance). Billing-distorted days use the baseline instead.</td></tr>
    <tr><td>New loss</td><td>Excess over the district's own baseline, from the unbilled-water and night-flow channels. Night flow converted at a night-day factor of ${a.night_day_factor_h ?? 20} h.</td></tr>
    <tr><td>Value</td><td>Real losses at production cost, Tk ${a.production_cost_tk_per_kl ?? 25}/kL. Apparent losses at the residential tariff, Tk ${a.tariff_tk_per_kl ?? 15.18}/kL. Both are Dhaka WASA figures from press reports.</td></tr>
    <tr><td>Leakage index</td><td>IWA UARL = (18·Lm + 0.8·Nc)·P with connections ≈ population / ${a.persons_per_connection ?? 40}. Shown as an upper bound and flagged indicative: Dhaka districts sit below the formula's calibrated range (3,000 connections, 25 m).</td></tr>
    <tr><td>Why not absolute night flow</td><td>Dhaka buildings refill underground and rooftop tanks overnight, so much of the night inflow is legitimate. Absolute minimum-night-flow methods would call that leakage. We measure change against each district's own baseline instead.</td></tr></table>`;
}
function showFaults(f) {
  $("#fModel").checked = f.model_down; $("#fDb").checked = f.db_down;
  document.querySelectorAll(".fRole").forEach((c) => c.checked = f.roles_down.includes(c.value));
}
// Change only the switch that was pressed, on top of the server's current state, so two screens can't undo each other.
async function setFaults(ev) {
  const el = ev.target; S.faultAt = Date.now();
  try {
    const cur = (await api("/api/system")).faults, body = {};
    if (el.id === "fModel") body.model_down = el.checked;
    else if (el.id === "fDb") body.db_down = el.checked;
    else body.roles_down = el.checked ? [...new Set([...cur.roles_down, el.value])] : cur.roles_down.filter((r) => r !== el.value);
    const f = await api("/api/admin/faults", { method: "POST", body: JSON.stringify(body) });
    S.faultAt = Date.now(); showFaults(f);
    toast(el.checked ? `Switched off on purpose: ${esc(el.closest("label").textContent.trim())}. Watch the Tonight screen.` : "Back on.");
  } catch (e) { toast(esc(e.message), true); }
  await refresh(); renderInbox().catch(() => {});
}
["#fModel", "#fDb"].forEach((s) => $(s).onchange = setFaults); document.querySelectorAll(".fRole").forEach((c) => c.onchange = setFaults);
$("#resetBtn").onclick = async () => { if (!confirm("Reset to baseline? All replayed scenarios and case changes are cleared.")) return; await api("/api/reset", { method: "POST" }); toast("Baseline reloaded"); S.sel = null; await refresh(); renderSystem(); };
$("#holdoutBtn").onclick = async () => { const r = await api("/api/holdout-selftest", { method: "POST" }); $("#scenarioResult").textContent = "Holdout self-test (ground truth used offline only)\n" + r.results.map((x) => `${x.dma_id}: night flow ${x.night_flow_kl_h} (${x.nf_uplift_pct > 0 ? "+" : ""}${x.nf_uplift_pct}%) → P(loss)=${fmt(x.model_p_loss, 3)} predicted=${x.predicted} truth=${x.ground_truth} ${x.correct ? "✓" : "✗"}`).join("\n") + `\naccuracy ${r.accuracy}`; };
$("#invalidBtn").onclick = async () => { const r = await api("/api/selftest/invalid-ingest", { method: "POST" }); $("#scenarioResult").textContent = `invalid_ingest.csv → accepted ${r.accepted}, rejected ${r.rejected}\n` + r.rejections.map((x) => `row ${x.row}: ${x.errors.join("; ")}`).join("\n"); };

// ------------------------------------------------------------------ model ops
const MROW = [["heldout_auc", "Held-out ROC-AUC", 1, 4], ["heldout_brier", "Held-out Brier (lower is better)", -1, 4], ["heldout_stale_brier", "Brier on stale-feed cases", -1, 4],
  ["benchmark_recall", "Benchmark: leaks found", 1, 3], ["benchmark_false_alarm_rate", "Benchmark: false alarms", -1, 3], ["benchmark_net_tk", "Benchmark: net value (Tk)", 1, 0], ["field_accuracy", "Accuracy on field outcomes", 1, 3]];
function compareTable(ch, cl) {
  return `<table><tr><th>Test</th><th class="num">Champion</th><th class="num">Challenger</th></tr>${MROW.filter(([k]) => ch[k] != null || cl[k] != null).map(([k, n, dir, d]) => {
    const a = ch[k], b = cl[k], cls = a == null || b == null || a === b ? "" : (b - a) * dir > 0 ? "better" : "worse";
    const f = (v) => (v == null ? "–" : k === "benchmark_net_tk" ? tk(v) : fmt(v, d));
    return `<tr><td>${n}</td><td class="num">${f(a)}</td><td class="num ${cls}"><b>${f(b)}</b></td></tr>`; }).join("")}</table>`;
}
async function renderModels() {
  const m = await api("/api/models");
  const ch = m.champion, cs = m.challengers || [], last = cs[0];
  const flagged = (m.recent_predictions || []).filter((r) => (r.ood || []).length).length;
  $("#modelTop").innerHTML = `<div class="kpis cards">
    <div class="kpi accent"><div class="k">Live model</div><div class="v" style="font-size:20px">${esc(ch.model_version)}</div><div class="s">${ch.is_shipped ? "the model we shipped" : "promoted from a challenger"} · trained ${esc((ch.trained_at || "").slice(0, 10))}</div></div>
    <div class="kpi"><div class="k">Predictions logged</div><div class="v">${kl(m.predictions_logged)}</div><div class="s">each with the exact inputs the model saw</div></div>
    <div class="kpi"><div class="k">Field labels</div><div class="v">${m.labelled_outcomes}</div><div class="s">resolved cases joined to the prediction made before the visit</div></div>
    <div class="kpi"><div class="k">Unfamiliar inputs</div><div class="v">${flagged}<small>of ${(m.recent_predictions || []).length}</small></div><div class="s">latest predictions outside the training range</div></div>
    <div class="kpi"><div class="k">Trained on</div><div class="v">${kl((ch.trained_on || {}).simulated_episodes)}</div><div class="s">simulated episodes${(ch.trained_on || {}).field_outcomes ? ` + ${ch.trained_on.field_outcomes} field outcomes` : ""}</div></div></div>`;
  $("#challengerBox").innerHTML = last ? `<div class="kv">${esc(last.model_version)} · trained ${esc((last.trained_at || "").replace("T", " ").slice(0, 16))} UTC on ${kl(last.trained_on.simulated_episodes)} simulated episodes + ${last.trained_on.field_outcomes} field outcomes (weight ${last.trained_on.field_outcome_weight})</div>
    ${compareTable(last.evaluation.champion, last.evaluation.challenger)}
    <h3>Promotion gate ${last.gate.passed ? '<span class="chip case">passed</span>' : '<span class="chip stale">blocked</span>'}</h3>
    <div class="gate">${last.gate.checks.map((g) => `<div class="${g.ok ? "" : "no"}">${esc(g.rule)}</div>`).join("")}</div>
    <div class="row" style="margin-top:16px">${last.model_version === ch.model_version ? '<span class="chip case">this challenger is live</span>' : `<button class="btn green" id="promoteBtn" ${last.gate.passed ? "" : "disabled"}>Promote to live</button>`}
      <button class="btn ghost" id="rollbackBtn" ${ch.is_shipped ? "disabled" : ""}>Roll back</button></div>
    <div class="callout">${last.gate.passed ? "The gate passed, but nothing changes until a person clicks Promote." : "The gate blocks promotion. A model that finds more leaks but sends crews on more wasted trips does not go live."} Both models are scored on the same held-out simulated set and the same benchmark districts. ${esc(last.evaluation.challenger.heldout || "")}</div>`
    : `<div class="small muted">No challenger yet. Click Train challenger: it retrains on fresh simulated data plus every field outcome so far, then runs both models through the same tests. Takes about 20 seconds.</div>
       <div class="row"><button class="btn ghost" id="rollbackBtn" ${ch.is_shipped ? "disabled" : ""}>Roll back</button></div>`;
  $("#modelHistory").innerHTML = m.history.length ? `<div class="timeline">${m.history.map((r) => `<div class="tl"><div class="t">${esc(r.ts)} · ${esc(r.actor)} (${esc(r.actor_role)})</div><b>${esc(r.action.replace(/_/g, " "))}</b> ${esc(r.entity_id)}<div class="small muted">${esc(Object.entries(r.details || {}).filter(([, v]) => v != null && typeof v !== "object").map(([k, v]) => `${k}=${v}`).join(" · "))}</div></div>`).join("")}</div>`
    : `<div class="small muted">No model changes yet. Training, promotion and rollback are written here with who did it.</div>`;
  const rp = m.recent_predictions || [];
  $("#predLog").innerHTML = `<table><tr><th>Time</th><th>District</th><th>Model</th><th class="num">P(loss)</th><th class="num">Score</th><th class="num">Rank</th><th>Inputs outside training range</th></tr>${rp.map((r) => `<tr><td class="small">${esc((r.ts || "").slice(11, 19))}</td><td>${esc(r.dma_id)}</td><td class="small muted">${esc(r.model_version || "fallback")}</td><td class="num">${fmt(r.p_loss, 3)}</td><td class="num">${fmt(r.score, 1)}</td><td class="num">${r.rank}</td><td>${(r.ood || []).length ? r.ood.map((o) => `<span class="chip ood">${esc(o)}</span>`).join(" ") : '<span class="muted small">none</span>'}</td></tr>`).join("")}</table>`;
  const pb = $("#promoteBtn");
  if (pb) pb.onclick = async () => { if (!confirm(`Promote ${last.model_version} to live? The ranking will be recomputed with it.`)) return;
    try { await api(`/api/models/${last.model_version}/promote`, { method: "POST" }); toast("Challenger is live. Ranking recomputed."); await refresh(); renderModels(); } catch (e) { toast(`<b>Blocked:</b> ${esc(e.message)}`, true); } };
  const rb = $("#rollbackBtn");
  if (rb) rb.onclick = async () => { try { const r = await api("/api/models/rollback", { method: "POST" }); toast(`Rolled back to ${esc(r.active || "the shipped model")}`); await refresh(); renderModels(); } catch (e) { toast(esc(e.message), true); } };
}
$("#trainBtn").onclick = async () => {
  const b = $("#trainBtn"); b.disabled = true; b.innerHTML = '<span class="spinner"></span> Training and testing…';
  try { const r = await api("/api/models/challenger", { method: "POST" }); toast(`${esc(r.model_version)} trained in ${r.train_seconds}s · gate ${r.gate.passed ? "passed" : "blocked"}`, !r.gate.passed); renderModels(); }
  catch (e) { toast(esc(e.message), true); } finally { b.disabled = false; b.textContent = "Train challenger"; }
};

// ------------------------------------------------------------------ explain mode: tags every part with what it is
$("#explainT").onclick = () => { document.body.classList.toggle("explain"); localStorage.setItem("explain", document.body.classList.contains("explain") ? "1" : ""); };
if (localStorage.getItem("explain")) document.body.classList.add("explain");

// ------------------------------------------------------------------ who is using it: each role gets its own home and buttons
async function applyRole(goHome) {
  Object.assign(ME, await api("/api/me"));
  document.body.dataset.role = ME.role;
  document.querySelectorAll(".tabs button").forEach((b) => {
    const ok = (b.dataset.roles || "").split(" ").includes(ME.role);
    b.classList.toggle("hidden", !ok);
    const lbl = b.getAttribute("data-label-" + ME.role); if (lbl) b.textContent = lbl;
  });
  const cur = document.querySelector(`.tabs button[data-tab="${S.tab}"]`);
  if (goHome || !cur || cur.classList.contains("hidden")) document.querySelector(`.tabs button[data-tab="${ME.home}"]`).click();
  renderInbox().catch(() => {});
}

// ------------------------------------------------------------------ to-do lists: coordinator decisions, analyst desk, crew jobs
S.dismissed = new Set(JSON.parse(sessionStorage.getItem("dismissed") || "[]"));
S.open = {};
const KIND = { trip: "Crew trip to approve", escalation: "Help requested", close: "Work finished", desk: "Desk check", job: "Job" };
function taskCard(t, i) {
  const m = t.money || {}, key = `${t.kind}:${t.dma_id}`;
  const crewPick = t.crews && (t.kind === "escalation" || !t.crew)
    ? `<select class="crewSel">${t.crews.map((c) => `<option value="${esc(c.crew_id)}">${esc(c.crew_name)}</option>`).join("")}</select>` : "";
  const btn = (b) => `<button class="btn ${b.style === "primary" ? "" : "ghost"}" data-act="${b.act}" data-i="${i}">${esc(b.label)}</button>`;
  const open = S.open[key];
  const choices = open && t.choices ? `<div class="choices"><span>${open === "finish" ? "What did you find?" : "Why is it not a leak?"}</span>${t.choices.map(([v, l]) => `<button class="choice" data-choice="${esc(v)}" data-i="${i}" data-for="${open}">${esc(l)}</button>`).join("")}</div>` : "";
  const helpBox = open === "help" ? `<div class="choices"><input class="helpNote" placeholder="What do you need? e.g. leak found, need a repair crew" style="flex:1"><button class="btn" data-act="help_send" data-i="${i}">Send to control room</button></div>` : "";
  return `<article class="task k-${t.kind}">
    <div class="task-top"><div><div class="task-k"><span class="rk">${t.rank}</span>${esc(KIND[t.kind] || "")}</div><h3 class="task-h">${esc(t.title)}</h3></div>
      ${m.tk_day ? `<div class="task-m"><b>${tk(m.tk_day)}</b><span>a day while it waits</span><span>${kl(m.people)} people's daily water</span></div>` : ""}</div>
    <p class="task-g">${esc(t.gist)} ${["trip", "escalation", "job"].includes(t.kind) ? `<span class="sure ${t.band}">${esc(t.sure)}</span>` : ""}</p>
    ${t.who_asked ? `<p class="task-n"><b>${esc(t.who_asked)}:</b> ${esc(t.note || "asked for help")}</p>` : t.note ? `<p class="task-n">${esc(t.note)}</p>` : ""}
    ${t.facts && t.facts.length ? `<ul class="task-f">${t.facts.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>` : ""}
    <div class="task-do"><span>${t.kind === "trip" ? "Plan" : "Next step"}</span>${esc(t.do)}</div>
    ${t.bn ? `<div class="bn small" style="margin-top:12px">${esc(t.bn)}</div>` : ""}
    ${t.waiting ? `<p class="task-n">${esc(t.waiting)}</p>` : ""}
    ${t.review_required && t.buttons.some((b) => b.act === "send_crew") ? `<label class="chk"><input type="checkbox" class="revChk"> I looked at the evidence. <span class="muted small">${esc(t.review_reason)}</span></label>` : ""}
    <div class="task-act">${crewPick}${t.buttons.map(btn).join("")}
      ${t.lat ? `<a class="btn ghost" target="_blank" href="https://www.google.com/maps/search/?api=1&query=${t.lat},${t.lon}">Open in maps</a>` : ""}
      <button class="linkbtn" data-see="${esc(t.dma_id)}">See details</button></div>
    ${choices}${helpBox}
  </article>`;
}
function renderTasks(el, d, emptyMsg) {
  const tasks = d.tasks.filter((t) => !S.dismissed.has(`${t.kind}:${t.dma_id}`));
  S.tasks = tasks;
  el.innerHTML = tasks.length ? tasks.map(taskCard).join("") : `<div class="allclear"><b>All clear.</b> ${esc(emptyMsg)}</div>`;
  el.querySelectorAll("[data-act]").forEach((b) => b.onclick = () => doAct(tasks[+b.dataset.i], b.dataset.act, b.closest(".task"), b));
  el.querySelectorAll("[data-choice]").forEach((b) => b.onclick = () => doAct(tasks[+b.dataset.i], b.dataset.for + "_pick", b.closest(".task"), b, b.dataset.choice));
  el.querySelectorAll("[data-see]").forEach((b) => b.onclick = () => { document.querySelector('[data-tab="command"]').click(); selectDma(b.dataset.see); setTimeout(() => $("#detail").scrollIntoView({ behavior: "smooth", block: "start" }), 200); });
}
const fyiHTML = (f) => f.length ? `<div class="fyi">${f.map((x) => `<div>${esc(x)}</div>`).join("")}</div>` : "";
async function renderInbox() {
  const d = await api("/api/inbox");
  S.inbox = d;
  if (ME.role === "coordinator") {
    const n = d.tasks.filter((t) => !S.dismissed.has(`${t.kind}:${t.dma_id}`)).length;
    $("#inboxBox").classList.remove("hidden");
    $("#inboxBox").innerHTML = `<div class="inbox-h"><div><div class="eyebrow-s">Needs your decision</div><h2>${n ? `${n} decision${n > 1 ? "s" : ""} waiting for you` : "Nothing needs you right now"}</h2></div>
      ${S.dismissed.size ? `<button class="linkbtn" id="undismiss">Show ${S.dismissed.size} set aside</button>` : ""}</div>${fyiHTML(d.fyi)}<div class="tasks" id="inboxTasks"></div>`;
    renderTasks($("#inboxTasks"), d, "The ranked list below shows every district.");
    if ($("#undismiss")) $("#undismiss").onclick = () => { S.dismissed.clear(); sessionStorage.removeItem("dismissed"); renderInbox(); };
  } else $("#inboxBox").classList.add("hidden");
  if (ME.role === "nrw_analyst") { $("#deskH").textContent = d.headline; $("#deskFyi").innerHTML = fyiHTML(d.fyi); renderTasks($("#deskList"), d, "New unclear signals land here on their own."); }
  if (ME.role === "crew_lead") { $("#jobsH").textContent = `${d.headline.replace(".", "")}, ${$("#actorSel").selectedOptions[0].textContent.split("· ")[1] || ""}`; $("#jobsFyi").innerHTML = fyiHTML(d.fyi); renderTasks($("#jobsList"), d, "You can leave this open. New jobs appear on their own."); drawJobsMap(d.tasks); }
}
async function doAct(t, a, card, btn, choice) {
  const key = `${t.kind}:${t.dma_id}`;
  if (a === "dismiss") { S.dismissed.add(key); sessionStorage.setItem("dismissed", JSON.stringify([...S.dismissed])); toast(`Set aside: ${esc(t.dma_name)}. It stays in the ranked list.`); return renderInbox(); }
  if (["not_leak", "finish", "help"].includes(a)) { S.open[key] = S.open[key] === a ? null : a; return renderTasks(btn.closest(".tasks"), S.inbox, ""); }
  let cid = t.case && t.case.case_id;
  const ensureCase = async () => { if (!cid) cid = (await api("/api/cases", { method: "POST", body: JSON.stringify({ dma_id: t.dma_id }) })).case_id; };
  const move = (to, more = {}) => api(`/api/cases/${cid}/transition`, { method: "POST", body: JSON.stringify({ to_status: to, ...more }) });
  const OUT = Object.fromEntries(t.choices || []);
  btn.disabled = true;
  try {
    let msg = "";
    if (a === "send_crew") {
      const sel = card.querySelector(".crewSel"), rc = card.querySelector(".revChk");
      const crew = sel ? t.crews.find((c) => c.crew_id === sel.value) : t.crew;
      if (!crew) throw new Error("No crew is on shift right now.");
      if (rc && !rc.checked) { rc.closest("label").classList.add("shake"); setTimeout(() => rc.closest("label").classList.remove("shake"), 600); throw new Error("Tick the box first: this one needs a look at the evidence before anyone is sent."); }
      await ensureCase();
      await move("assigned", { assigned_to: crew.crew_id, sent_to: crew.assignee_role || crew.crew_id, owner: ME.name, next_step: t.do, confirm_review: !!(rc && rc.checked) });
      msg = `${crew.crew_name} sent to ${t.dma_name}. The crew lead sees it now, in Bangla.`;
    } else if (a === "close_case") { await move("closed", { note: "closed from the decisions list" }); msg = `Closed. The result is saved and can train the next model.`; }
    else if (a === "not_leak_pick") { await ensureCase(); await move("false_positive", { resolution: choice, note: OUT[choice] }); msg = `Marked not a leak (${OUT[choice]}). No crew will be sent.`; }
    else if (a === "needs_crew") { await ensureCase(); await move("escalated", { next_step: "Coordinator: please send a crew", note: `Analyst checked it: ${t.gist}` }); msg = `Sent to the coordinator. It is at the top of their list now.`; }
    else if (a === "accept") { await move("acknowledged"); msg = "Job accepted. The control room can see it."; }
    else if (a === "start") { await move("in_progress"); msg = "Work started. Tap Finished when you're done."; }
    else if (a === "finish_pick") {
      if (choice === "leak_found_needs_excavation") { await move("escalated", { resolution: choice, note: "Leak found, needs a digging crew" }); msg = "Thanks. The control room has been asked to send a digging crew."; }
      else { await move("resolved", { resolution: choice, note: OUT[choice] }); msg = `Saved: ${OUT[choice]}. Thank you.`; }
    } else if (a === "help_send") { const note = card.querySelector(".helpNote").value || "Need help on site"; await move("escalated", { note }); msg = "Sent to the control room."; }
    S.open[key] = null;
    toast(esc(msg)); await refresh(); await renderInbox();
  } catch (e) { toast(esc(e.message), true); } finally { btn.disabled = false; }
}
const J = { map: null, layer: null };
function drawJobsMap(tasks) {
  if (!window.L) return;
  if (!J.map) { J.map = L.map("jobsMap", { zoomControl: true, attributionControl: true, zoomSnap: 1 }).setView([23.78, 90.39], 12);
    L.tileLayer("/tiles/{z}/{x}/{y}.png", { maxZoom: 18, attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>', className: "basetiles" }).addTo(J.map);
    J.layer = L.layerGroup().addTo(J.map); new ResizeObserver(() => J.map.invalidateSize()).observe($("#jobsMap")); }
  J.layer.clearLayers();
  const pts = tasks.filter((t) => t.lat).map((t, i) => { J.layer.addLayer(L.marker([t.lat, t.lon], { icon: L.divIcon({ className: "mkwrap", iconSize: null, html: `<div class="mk top"><b>${i + 1}</b><span>${esc(t.dma_name)}</span></div>` }) })); return [t.lat, t.lon]; });
  setTimeout(() => { J.map.invalidateSize(); if (pts.length) J.map.fitBounds(L.latLngBounds(pts).pad(pts.length > 1 ? 0.4 : 0.02), { maxZoom: 15 }); }, 50);
}

// ------------------------------------------------------------------ live activity: server-sent events, instant redraw
const EVK = { report: "Complaint", meter: "Meter", sensor: "Sensor", case: "Case", rank: "Ranking", system: "System", fault: "Test", reset: "Reset" };
S.feedN = 0; S.unseen = 0; S.live = false;
function setLive(on) {
  S.live = !!on; document.body.classList.toggle("is-live", S.live);
  $("#liveTxt").textContent = S.live ? "Live · stop" : "Go live";
  if (S.live) openDock(true);
}
function openDock(open) {
  $("#dock").classList.toggle("collapsed", !open);
  if (open) { S.unseen = 0; $("#dockNew").classList.add("hidden"); }
}
$("#dockToggle").onclick = () => openDock($("#dock").classList.contains("collapsed"));
function addFeed(e) {
  const f = $("#feed"), empty = f.querySelector(".feed-empty"); if (empty) empty.remove();
  const el = document.createElement("div");
  el.className = `ev k-${e.kind}`; if (e.dma_id) { el.dataset.dma = e.dma_id; el.title = "Show this district"; }
  const t = new Date(e.ts); const hh = t.toLocaleTimeString("en-GB", { hour12: false });
  el.innerHTML = `<span class="ev-k">${esc(EVK[e.kind] || e.kind)}</span><div><div class="ev-t">${esc(e.text)}</div><div class="ev-s">${hh}${e.step ? ` · update ${e.step} of ${e.total}` : ""}</div></div>`;
  if (e.dma_id) el.onclick = () => { const b = document.querySelector('[data-tab="command"]'); if (!b.classList.contains("hidden")) b.click(); selectDma(e.dma_id); };
  f.prepend(el); while (f.children.length > 60) f.lastChild.remove();
  $("#dockMeta").textContent = `last update ${hh}`;
  if ($("#dock").classList.contains("collapsed")) { S.unseen++; $("#dockNew").textContent = S.unseen; $("#dockNew").classList.remove("hidden"); }
}
let refreshTimer = null;
function scheduleRefresh() {
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(async () => {
    await refresh(); renderInbox().catch(() => {});
    if (S.tab === "command" && S.sel) loadDetail(S.sel); else if (S.tab !== "command") refreshTab();
  }, 250);
}
S.lastEv = 0;
function handleEvent(e) {
  if (e.id <= S.lastEv) return; S.lastEv = e.id;
  if (e.kind === "live") setLive(e.running);
    if (e.kind === "reset") { $("#feed").innerHTML = ""; S.sel = null; S.dismissed.clear(); sessionStorage.removeItem("dismissed"); S.prevScore = null; }
    if (!e.quiet) addFeed(e);
    scheduleRefresh();
}
// Server-sent events first. Some proxies and tunnels hold the stream back; if no hello arrives in 4 s,
// fall back to asking for new events every 2 s. The screen behaves the same either way.
function connectStream() {
  let hello = false;
  const es = new EventSource("/api/stream");
  es.addEventListener("hello", (m) => { hello = true; setLive(JSON.parse(m.data).running); $("#dock").classList.remove("offline"); });
  es.onmessage = (m) => handleEvent(JSON.parse(m.data));
  es.onerror = () => { if (hello) { $("#dock").classList.add("offline"); $("#dockMeta").textContent = "reconnecting…"; } };
  setTimeout(() => { if (!hello) { es.close(); pollEvents(); } }, 4000);
}
async function pollEvents() {
  try {
    const d = await api("/api/live");
    setLive(d.running); $("#dock").classList.remove("offline");
    d.recent.filter((e) => e.id > S.lastEv).forEach(handleEvent);
  } catch { $("#dockMeta").textContent = "reconnecting…"; }
  setTimeout(pollEvents, 2000);
}
$("#liveBtn").onclick = async () => {
  try { await api(S.live ? "/api/live/stop" : "/api/live/start", { method: "POST" }); }
  catch (e) { toast(esc(e.message), true); }
};
$("#resetDemoBtn").onclick = async () => {
  if (!confirm("Start over?\n\nThis clears the demo: live data, crew actions, cases and replayed scenarios all go back to the starting point.")) return;
  const b = $("#resetDemoBtn"); b.disabled = true; b.textContent = "Resetting…";
  try { await api("/api/reset", { method: "POST" }); S.doneOpen = false; toast("Back to the starting point."); }
  catch (e) { toast(esc(e.message), true); } finally { b.disabled = false; b.textContent = "Reset demo"; }
};
connectStream();

// ------------------------------------------------------------------ refresh loop
async function refresh() {
  try {
    const q = await api("/api/queue");
    S.queue = q; renderTop(q); renderKpis(q); renderQueue(q);
    $("#dispatchMini").innerHTML = q.dispatch_plan ? dispatchHTML(q.dispatch_plan) : `<div class="small muted">unavailable (read-only snapshot)</div>`;
    if (!S.sel && q.items.length) { S.sel = (q.items.find((it) => !it.handled) || q.items[0]).dma_id; loadDetail(S.sel); }
    if (S.tab === "command" && !q.cached) renderMap().catch(() => {});
  } catch (e) { $("#banner").className = "banner red"; $("#banner").textContent = "API unreachable: " + e.message + " (retrying)"; }
}
function refreshTab() {
  const f = { cases: renderCases, reports: renderReports, dispatch: renderDispatch, ingest: renderIngest, system: renderSystem, evidence: renderEvidence, models: renderModels, desk: renderInbox, jobs: renderInbox }[S.tab];
  if (f) Promise.resolve().then(f).catch((e) => toast(esc(e.message), true));
}
// deep links: #dma=DMA-DHN-003&tab=cases (handy during the live demo)
const HASH = Object.fromEntries(location.hash.slice(1).split("&").filter(Boolean).map((kv) => kv.split("=")));
if (HASH.dma) S.sel = decodeURIComponent(HASH.dma);
if (HASH.tab) { const b = document.querySelector(`[data-tab="${HASH.tab}"]`); if (b) setTimeout(() => b.click(), 0); }
applyRole(false).then(() => { if (S.sel) loadDetail(S.sel); });
let lastVer = null;
setInterval(async () => { if (S.live) return; /* the stream drives updates; this poll is only a fallback */ await refresh(); if (S.queue && S.queue.data_version !== lastVer) { lastVer = S.queue.data_version; renderInbox().catch(() => {}); if (S.sel && S.tab === "command") loadDetail(S.sel); if (S.tab !== "command") refreshTab(); } }, 15000);
refresh();
