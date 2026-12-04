// AquaSentinel operator UI: dependency-free so it works offline at the venue.
const S = { queue: null, sel: null, detail: null, tab: "command", system: null, cases: [], auditFor: null };
const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (n, d = 0) => (n === null || n === undefined ? "–" : Number(n).toFixed(d));
const actor = () => { const [role, name] = $("#actorSel").value.split("|"); return { role, name }; };
const FACTOR_LABEL = { loss_likelihood: "Loss likelihood", impact: "Impact", citizen_signal: "Citizen signal", hydraulic_stress: "Hydraulic stress", urgency: "SLA / WO urgency" };
const HYP = { physical_loss: "suspected loss", billing_artifact: "billing artifact", demand_surge: "demand surge", report_driven_unverified: "report-driven, needs verification", stale_pressure_feed: "stale feed", no_significant_pattern: "no significant pattern" };

async function api(path, opts = {}) {
  const a = actor();
  const headers = { "X-Actor": a.name, "X-Actor-Role": a.role, ...(opts.body && !(opts.body instanceof FormData) ? { "Content-Type": "application/json" } : {}) };
  const r = await fetch(path, { ...opts, headers: { ...headers, ...(opts.headers || {}) } });
  const txt = await r.text();
  let data; try { data = JSON.parse(txt); } catch { data = txt; }
  if (!r.ok) throw Object.assign(new Error((data && (data.error || data.detail)) || r.statusText), { status: r.status, data });
  return data;
}
function toast(msg, bad) { const t = document.createElement("div"); t.className = "toast " + (bad ? "bad" : ""); t.innerHTML = msg; document.body.appendChild(t); setTimeout(() => t.remove(), 4500); }

// ------------------------------------------------------------------ tabs
document.querySelectorAll(".tabs button").forEach((b) => b.onclick = () => {
  document.querySelectorAll(".tabs button").forEach((x) => x.classList.toggle("active", x === b));
  document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x.id === "tab-" + b.dataset.tab));
  S.tab = b.dataset.tab; refreshTab();
});
$("#actorSel").onchange = () => { if (S.sel) loadDetail(S.sel); };

// ------------------------------------------------------------------ top bar
function renderTop(q) {
  const asof = new Date(q.as_of);
  const local = new Date(asof.getTime() + 6 * 3600e3).toISOString().slice(11, 16);
  $("#clock").innerHTML = `Sim clock ${esc(q.as_of.replace("T", " ").replace("Z", " UTC"))} · ${local} BD`;
  const mode = q.mode || "normal";
  $("#modeBadge").className = "badge " + mode; $("#modeBadge").textContent = mode.replace(/_/g, " ").toUpperCase();
  const rs = q.role_status || {};
  const names = { temporal: "Temporal", hydraulic: "Hydraulic", reports: "Reports NLP", impact: "Impact", loss_model: "Loss model" };
  $("#roleHealth").innerHTML = Object.entries(names).map(([k, n]) => `<span class="pill ${rs[k] === "ok" ? "ok" : "down"}" title="${esc(rs[k])}">${n} ${rs[k] === "ok" ? "●" : "✕"}</span>`).join("") +
    `<span class="pill">policy ${esc(q.policy_version)}</span><span class="pill">model ${esc((q.model_version || "").slice(0, 22))}</span>`;
  const msgs = [];
  if (q.cached) msgs.push(["red", q.notice]);
  if (q.global_ingest_status && q.global_ingest_status !== "ok") msgs.push(["", `Ingest status: ${q.global_ingest_status.toUpperCase()}. Degraded DMAs: ${(q.degraded_dmas || []).join(", ")}. Their confidence is capped and their ranks are frozen at the last live timestamp.`]);
  if (rs.loss_model && rs.loss_model !== "ok") msgs.push(["", "Loss model unavailable: FALLBACK ranker in use (fixed weights). Every item needs human review."]);
  Object.entries(rs).filter(([k, v]) => k !== "loss_model" && v !== "ok").forEach(([k]) => msgs.push(["", `Role down: ${k}. Remaining roles are fused and the gap is shown on each item.`]));
  const b = $("#banner");
  if (msgs.length) { b.className = "banner " + (msgs.some((m) => m[0] === "red") ? "red" : ""); b.innerHTML = msgs.map((m) => "⚠ " + esc(m[1])).join("<br>"); }
  else b.className = "banner hidden";
}

// ------------------------------------------------------------------ queue
function chipsFor(it) {
  const c = it.hypotheses.map((h) => `<span class="chip">${esc(HYP[h] || h)}</span>`);
  if (it.review_required) c.push(`<span class="chip review">review required</span>`);
  if (it.frozen) c.push(`<span class="chip frozen">rank frozen ${esc((it.frozen.at || "").slice(11, 16))}Z</span>`);
  if (["stale", "offline"].includes(it.feed_status)) c.push(`<span class="chip stale">feed ${esc(it.feed_status)}</span>`);
  if (it.case) c.push(`<span class="chip case">${esc(it.case.case_id)} · ${esc(it.case.status)}${it.case.owner ? " · " + esc(it.case.owner) : ""}</span>`);
  return c.join("");
}
function renderQueue(q) {
  $("#queueMeta").textContent = `${q.items.length} DMAs · ${q.items.filter((i) => i.review_required).length} need review`;
  $("#queueList").innerHTML = q.items.map((it) => {
    const total = it.factors.reduce((a, f) => a + f.points, 0) || 1;
    return `<div class="qcard ${S.sel === it.dma_id ? "sel" : ""}" data-dma="${esc(it.dma_id)}">
      <div class="qtop"><span class="rank">#${it.rank}</span><div><div class="qname">${esc(it.dma_id)}</div><div class="qsub">${esc(it.dma_name)}</div></div>
      <span class="score">${fmt(it.priority_score)}</span></div>
      <div class="qsub" style="margin-top:4px">${esc(it.action_label)}</div>
      <div class="chips"><span class="conf ${it.confidence_band}">conf ${it.confidence_band} ${fmt(it.confidence, 2)}</span>${chipsFor(it)}</div>
      <div class="fbar" title="ranking factors">${it.factors.map((f) => `<div class="f-${f.factor}" style="width:${(100 * f.points) / Math.max(total, 1)}%"></div>`).join("")}</div>
    </div>`;
  }).join("");
  document.querySelectorAll(".qcard").forEach((el) => el.onclick = () => { S.sel = el.dataset.dma; renderQueue(S.queue); loadDetail(S.sel); });
}

// ------------------------------------------------------------------ sparkline
function spark(series, key, base, label, color) {
  if (!series || !series.length) return "";
  const W = 420, H = 90, P = 22;
  const vals = series.map((s) => s[key]).concat(base != null ? [base] : []);
  const mn = Math.min(...vals), mx = Math.max(...vals), rng = mx - mn || 1;
  const x = (i) => P + (i * (W - 2 * P)) / Math.max(series.length - 1, 1), y = (v) => H - 14 - ((v - mn) / rng) * (H - 28);
  const path = series.map((s, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(s[key]).toFixed(1)}`).join("");
  const pts = series.map((s, i) => `<circle cx="${x(i)}" cy="${y(s[key])}" r="2.6" fill="${s.generated ? "#0a1020" : color}" stroke="${color}" stroke-width="1.2"><title>${esc(s.ts.slice(0, 10))}: ${fmt(s[key], 1)}${s.generated ? " (generated history)" : ""} ${esc((s.flags || []).join("|"))}</title></circle>`).join("");
  const bl = base != null ? `<line x1="${P}" x2="${W - P}" y1="${y(base)}" y2="${y(base)}" stroke="#94a3b8" stroke-dasharray="4 3"/><text x="${W - P}" y="${y(base) - 3}" fill="#94a3b8" font-size="9" text-anchor="end">baseline ${fmt(base, 1)}</text>` : "";
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%"><text x="${P}" y="11" fill="#c7d2fe" font-size="10">${esc(label)}</text>${bl}<path d="${path}" fill="none" stroke="${color}" stroke-width="1.6"/>${pts}
    <text x="${P}" y="${H - 2}" fill="#64748b" font-size="9">${esc(series[0].ts.slice(5, 10))}</text><text x="${W - P}" y="${H - 2}" fill="#64748b" font-size="9" text-anchor="end">${esc(series[series.length - 1].ts.slice(5, 10))}</text></svg>`;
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
  if (!r) return `<div class="role down"><h4>${title}<span class="bad">DOWN</span></h4><div class="small bad">Role unavailable: fused without it, gap surfaced.</div></div>`;
  const sc = r[scoreKey] ?? r.score;
  return `<div class="role"><h4>${title}<span>${fmt(sc, 2)} <span class="muted small">conf ${fmt(r.confidence, 2)}</span></span></h4>
    <div class="meter"><div style="width:${Math.min(100, (sc || 0) * 100)}%"></div></div><ul>${lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ul></div>`;
}
function renderDetail() {
  const d = S.detail, it = d.item, R = d.roles, t = R.temporal, h = R.hydraulic, rp = R.reports, im = R.impact;
  const tl = t && t.available ? [...(t.patterns || []).flatMap((p) => p.evidence), ...(t.caveats || [])].slice(0, 6) : ["insufficient history"];
  const hl = h ? [...(h.evidence || []), ...(h.caveats || [])].slice(0, 6) : [];
  const rl = rp ? (rp.evidence.length ? rp.evidence : ["no recent reports"]) : [];
  const il = im ? [im.loss_probability != null ? `LightGBM P(physical loss) = ${fmt(im.loss_probability, 3)}` : "model unavailable: fallback weights",
    ...(im.model_top_factors || []).map((f) => `${f.feature}: ${f.contribution > 0 ? "+" : ""}${f.contribution}`),
    im.nrw_band_kl_day ? `NRW band ${fmt(im.nrw_band_kl_day.low)}–${fmt(im.nrw_band_kl_day.high)} kL/d (${im.nrw_band_kl_day.method})` : "",
    ...(im.critical_sites || []).filter((s) => s.within_radius).map((s) => `${s.site_type} ${s.name} at ${s.distance_m} m`)].filter(Boolean) : [];
  const caseObj = (d.cases || []).find((c) => c.status !== "closed");
  const maxPts = Math.max(...it.factors.map((f) => f.weight * 100));
  $("#detail").innerHTML = `
    <div class="dhead"><div><div class="kv">Rank #${it.rank} · ${esc(it.zone_code)}</div><h2>${esc(it.dma_id)}: ${esc(it.dma_name)}</h2></div>
      <div><div class="kv">Priority</div><div class="bigscore">${fmt(it.priority_score)}<span class="muted small">/100</span></div></div>
      <div><div class="kv">Confidence</div><span class="conf ${it.confidence_band}" style="font-size:13px">${it.confidence_band.toUpperCase()} ${fmt(it.confidence, 2)}</span>
        ${it.review_required ? `<div class="chip review" style="margin-top:4px">REVIEW REQUIRED: ${esc(it.review_reasons.join("; "))}</div>` : `<div class="small muted">No review flag. Dispatch still needs approval.</div>`}</div>
      <div><div class="kv">Ranker</div><div class="small">${esc(it.ranker)}<br>${esc(it.policy_version)}</div></div>
    </div>
    ${it.confidence_caps.length ? `<div class="small warn-t">Confidence capped: ${esc(it.confidence_caps.join(" · "))}</div>` : ""}
    <h3>Decision brief</h3><div class="card">${esc(it.explanation.text_en)}</div>
    <h3>বাংলা সতর্কবার্তা (Bangla alert) <button class="btn sm ghost" onclick="navigator.clipboard.writeText(S.detail.item.explanation.text_bn);toast('Copied')">copy</button></h3>
    <div class="bn">${esc(it.explanation.text_bn)}</div>
    <div class="small muted">${esc(it.explanation.generated_by)}</div>
    <div class="grid2">
      <div><h3>Ranking factors (explicit, weighted)</h3>${it.factors.map((f) => `<div class="factor"><span>${FACTOR_LABEL[f.factor]}</span><div class="meter"><div class="f-${f.factor}" style="width:${(100 * f.points) / maxPts}%"></div></div><span class="small">${fmt(f.value, 2)}×${f.weight} = <b>${fmt(f.points, 1)}</b></span></div>`).join("")}</div>
      <div><h3>Alternatives considered</h3>${it.alternatives.map((a) => `<div class="alt"><span>${esc(a.hypothesis)}</span><div class="meter"><div style="width:${a.support * 100}%;background:#a78bfa"></div></div><span class="small">${fmt(a.support, 2)}</span></div>`).join("")}</div>
    </div>
    <h3>Intelligence roles → fusion</h3>
    <div class="grid4">
      ${roleTile("temporal", "① Temporal / NRW anomaly", t && t.available ? t : (t ? { ...t, score: 0 } : null), "score", tl)}
      ${roleTile("hydraulic", "② Hydraulic / stress", h, "score", hl)}
      ${roleTile("reports", "③ Citizen reports NLP", rp, "score", rl)}
      ${roleTile("impact", "④ Impact ranker", im, "impact_score", il)}
    </div>
    <h3>Fusion policy: conflicts &amp; resolutions</h3>
    ${it.conflicts.length ? it.conflicts.map((c) => `<div class="conflict"><b>${esc(c.type)}</b>: ${esc(c.detail)}<br><span class="res">→ ${esc(c.resolution)}</span></div>`).join("") : `<div class="small muted">Signals do not conflict.</div>`}
    ${it.role_gaps.length ? `<div class="conflict"><b>role gap</b>: ${esc(it.role_gaps.join(", "))} unavailable<br><span class="res">→ fused remaining roles; confidence reduced; review required</span></div>` : ""}
    <div class="grid2">
      <div><h3>What humans still decide</h3><ul>${it.human_decisions.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
      <div><h3>Signals</h3>${t && t.series ? spark(t.series, "nf", t.baseline && t.baseline.nf_median, "Night flow kL/h (hollow = generated history)", "#38bdf8") + spark(t.series, "loss", t.baseline && t.baseline.loss_median, "Apparent loss = inflow − metered (kL/d)", "#f59e0b") : ""}</div>
    </div>
    <h3>Case ownership</h3>${caseBox(caseObj, it)}
    <h3>Reports mapped to this DMA (${d.reports.length})</h3>${reportsTable(d.reports, true)}
  `;
  wireCaseButtons(caseObj, it);
}

// ------------------------------------------------------------------ cases
const NEXT = { new: ["assigned", "escalated", "false_positive"], assigned: ["acknowledged", "assigned", "escalated"], acknowledged: ["in_progress", "escalated"],
  in_progress: ["resolved", "escalated"], escalated: ["assigned", "in_progress", "resolved"], resolved: ["closed", "in_progress"], false_positive: ["closed"], closed: [] };
const LABEL = { assigned: "Assign / send", acknowledged: "Acknowledge", in_progress: "Start work", resolved: "Resolve", escalated: "Escalate", false_positive: "Mark false positive", closed: "Close" };
function caseBox(c, it) {
  if (!c) return `<div class="row"><span class="muted">No open case for this DMA.</span><button class="btn" id="openCase">Open case from this recommendation</button></div>`;
  return `<div class="card" style="font-family:inherit">
    <b>${esc(c.case_id)}</b> · status <b>${esc(c.status)}</b> · owner <b>${esc(c.owner || "unowned")}</b> · sent to <b>${esc(c.sent_to || "–")}</b> · assigned <b>${esc(c.assigned_to || "–")}</b><br>
    next step: ${esc(c.next_step || it.action_label)} ${c.wo_id ? `· linked ${esc(c.wo_id)}` : ""} ${c.resolution ? `· resolution ${esc(c.resolution)}` : ""}
    <div class="row">${(NEXT[c.status] || []).map((s) => `<button class="btn sm ${s === "escalated" ? "warn" : s === "false_positive" ? "red" : s === "closed" || s === "resolved" ? "green" : ""}" data-to="${s}">${LABEL[s]}</button>`).join("")}
    <button class="btn sm ghost" data-audit="${esc(c.case_id)}">Audit trail</button></div></div>`;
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
    ${needAssign ? `<label>Assign to crew / person</label><br><select id="mAssign" style="width:100%">${crews.map((cr) => `<option value="${esc(cr.crew_id)}|${esc(cr.assignee_role || "")}" ${prop && prop.crew_id === cr.crew_id ? "selected" : ""}>${esc(cr.crew_id)} · ${esc(cr.crew_name)} · ${esc(cr.status)}${cr.usable ? "" : " (not available now)"}</option>`).join("")}</select>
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
async function renderCases() {
  const cs = await api("/api/cases");
  $("#casesTable").innerHTML = `<table><tr><th>Case</th><th>DMA</th><th>Status</th><th>Owner</th><th>Sent to / assigned</th><th>Next step</th><th>WO</th><th></th></tr>${cs.map((c) => `<tr><td>${esc(c.case_id)}</td><td>${esc(c.dma_id)}</td><td><b>${esc(c.status)}</b>${c.resolution ? `<br><span class="small muted">${esc(c.resolution)}</span>` : ""}</td><td>${esc(c.owner || "–")}</td><td>${esc(c.sent_to || "–")}<br><span class="small muted">${esc(c.assigned_to || "")}</span></td><td class="small">${esc(c.next_step || "")}</td><td>${esc(c.wo_id || "")}</td><td><button class="btn sm ghost" data-a="${esc(c.case_id)}">audit</button></td></tr>`).join("")}</table>`;
  document.querySelectorAll("[data-a]").forEach((b) => b.onclick = () => { S.auditFor = b.dataset.a; renderAudit(); });
  renderAudit();
}
async function renderAudit() {
  const rows = S.auditFor ? await api(`/api/cases/${S.auditFor}/audit`) : await api("/api/audit?limit=80");
  $("#auditFor").innerHTML = S.auditFor ? `${esc(S.auditFor)} <a href="#" id="auditAll">show all</a>` : "(all, newest first)";
  if ($("#auditAll")) $("#auditAll").onclick = (e) => { e.preventDefault(); S.auditFor = null; renderAudit(); };
  $("#auditList").innerHTML = `<div class="timeline">${rows.map((r) => `<div class="tl"><div class="t">${esc(r.ts)}${r.sim_ts ? ` · sim ${esc(r.sim_ts)}` : ""} · ${esc(r.actor)} (${esc(r.actor_role)})</div>
    <b>${esc(r.entity_type)} ${esc(r.entity_id)}</b>: ${esc(r.action)} ${r.from_status || r.to_status ? `<b>${esc(r.from_status || "∅")} → ${esc(r.to_status || "")}</b>` : ""}
    <div class="small muted">${esc(Object.entries(r.details || {}).filter(([k, v]) => v !== null && v !== "" && v !== false).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : v}`).join(" · "))}</div></div>`).join("")}</div>`;
}

// ------------------------------------------------------------------ reports
function reportsTable(rows, compact) {
  if (!rows.length) return `<div class="small muted">None.</div>`;
  return `<table><tr><th>ID</th><th>Time</th><th>Ch.</th><th>Text</th><th>Lang (label→detected)</th><th>Symptoms</th>${compact ? "" : "<th>DMA (method)</th>"}<th>Dedup</th></tr>${rows.map((a) => `<tr class="${a.dup_of ? "dup" : ""}">
    <td>${esc(a.report_id)}</td><td class="small">${esc(a.ts.slice(5, 16).replace("T", " "))}</td><td>${esc(a.channel)}</td><td>${esc(a.text)}</td>
    <td class="small">${esc(a.language)}${a.language_mislabelled ? ` → <b class="warn-t">${esc(a.language_detected)}</b>` : ""}<br><span class="muted">${esc(a.language_reason)}</span></td>
    <td class="small">${esc(a.symptoms.join(", ") || "–")}${a.negated && a.negated.length ? `<br><span class="muted">negated: ${esc(a.negated.join(","))}</span>` : ""}</td>
    ${compact ? "" : `<td class="small">${esc(a.dma_id || "UNRESOLVED")}<br><span class="muted">${esc(a.location.method)} (${fmt(a.location.confidence, 2)})</span>${a.location.needs_review ? `<br><span class="warn-t">needs review</span>` : ""}</td>`}
    <td class="small">${a.dup_of ? `dup of ${esc(a.dup_of)}<br><span class="muted">${esc(a.dup_reason)}</span>` : "unique"}</td></tr>`).join("")}</table>`;
}
async function renderReports() {
  const d = await api("/api/reports");
  $("#reportsTable").innerHTML = reportsTable(d.reports.slice().reverse(), false);
  $("#reportsReview").innerHTML = d.needs_review.length ? `<table><tr><th>ID</th><th>Text</th><th>Reason</th></tr>${d.needs_review.map((r) => `<tr><td>${esc(r.report_id)}</td><td>${esc(r.text)}</td><td class="small">${esc((r.location || {}).notes || "")}${esc(((r.location || {}).candidates || []).join(", "))}</td></tr>`).join("")}</table>` : `<div class="small muted">No ambiguous reports right now. Text such as "Mirpur" alone would be flagged here instead of being guessed.</div>`;
}

// ------------------------------------------------------------------ dispatch
function dispatchHTML(p, full) {
  const a = p.assignments.map((x) => `<div class="conflict" style="border-color:#22c55e;background:#0c1d12"><b>#${x.rank} ${esc(x.dma_id)}</b> → ${esc(x.crew_id)} ${esc(x.crew_name)} <span class="small muted">(${esc(x.match)})</span><br><span class="small">${esc(x.action)}</span><br><span class="small warn-t">${esc(x.status)}${x.review_required ? " · review required first" : ""}</span></div>`).join("") || `<div class="small muted">No assignments proposed.</div>`;
  const d = p.deferred.map((x) => `<div class="small">#${x.rank} ${esc(x.dma_id)}: <span class="muted">${esc(x.reason)}</span></div>`).join("");
  const k = p.desk_reviews.map((x) => `<div class="small">#${x.rank} ${esc(x.dma_id)} → ${esc(x.assignee)}: <span class="muted">${esc(x.action)}</span></div>`).join("");
  return a + (d ? `<h3>Deferred (crew limits)</h3>${d}` : "") + (k ? `<h3>Desk reviews</h3>${k}` : "") + `<div class="small muted" style="margin-top:6px">solver: ${esc(p.solver)} · objective ${esc(p.objective)}</div>`;
}
function renderDispatch() {
  const p = S.queue.dispatch_plan;
  $("#crewsTable").innerHTML = `<table><tr><th>Crew</th><th>Type</th><th>Role</th><th>Shift (UTC)</th><th>Status</th><th>On shift now</th><th>Max jobs</th></tr>${p.crews.map((c) => `<tr><td>${esc(c.crew_id)} ${esc(c.crew_name)}</td><td>${esc(c.crew_type)}</td><td>${esc(c.assignee_role)}</td><td class="small">${esc(c.shift_start.slice(11, 16))}–${esc(c.shift_end.slice(11, 16))}</td><td class="${c.status === "available" ? "ok" : "muted"}">${esc(c.status)}</td><td>${c.usable ? '<b class="ok">usable</b>' : c.on_shift ? "on shift" : "–"}</td><td>${c.max_jobs_per_shift}</td></tr>`).join("")}</table>`;
  $("#dispatchFull").innerHTML = dispatchHTML(p, true);
}

// ------------------------------------------------------------------ map
async function renderMap() {
  const m = await api("/api/map");
  const W = 380, H = 420;
  const lats = m.dmas.map((d) => d.centroid_lat), lons = m.dmas.map((d) => d.centroid_lon);
  const la0 = Math.min(...lats) - 0.012, la1 = Math.max(...lats) + 0.012, lo0 = Math.min(...lons) - 0.012, lo1 = Math.max(...lons) + 0.045;
  const X = (lon) => 10 + ((lon - lo0) / (lo1 - lo0)) * (W - 20), Y = (lat) => H - 10 - ((lat - la0) / (la1 - la0)) * (H - 20);
  const col = (d) => (["stale", "offline"].includes(d.feed) ? "#ef4444" : d.band === "high" ? "#22c55e" : d.band === "medium" ? "#f59e0b" : "#ef4444");
  const polys = m.polygons.map((f) => `<polygon points="${f.geometry.coordinates[0].map(([lo, la]) => `${X(lo)},${Y(la)}`).join(" ")}" fill="#1d4ed833" stroke="#3b82f6"/>`).join("");
  const sites = m.sites.map((s) => `<rect x="${X(s.lon) - 3}" y="${Y(s.lat) - 3}" width="6" height="6" fill="#f472b6"><title>${esc(s.name)} (${esc(s.site_type)})</title></rect>`).join("");
  const reps = m.reports.map((r) => `<circle cx="${X(r.lon)}" cy="${Y(r.lat)}" r="2" fill="#a78bfa" opacity="${r.dup ? 0.35 : 0.9}"/>`).join("");
  const dmas = m.dmas.map((d) => { const r = 6 + (d.score / 100) * 14; return `<g class="mdma" data-dma="${esc(d.dma_id)}" style="cursor:pointer"><circle cx="${X(d.centroid_lon)}" cy="${Y(d.centroid_lat)}" r="${r}" fill="${col(d)}33" stroke="${col(d)}" stroke-width="${S.sel === d.dma_id ? 3 : 1.5}" ${["stale", "offline"].includes(d.feed) ? 'stroke-dasharray="3 2"' : ""}/>
    <text x="${X(d.centroid_lon) + r + 3}" y="${Y(d.centroid_lat) + 3}" fill="#dfe7f5" font-size="10">#${d.rank} ${esc(d.dma_id.slice(4))} ${fmt(d.score)}</text><title>${esc(d.name)}: ${esc(d.hypotheses.join(", "))}</title></g>`; }).join("");
  $("#map").innerHTML = `<svg viewBox="0 0 ${W} ${H}">${polys}${sites}${reps}${dmas}</svg>`;
  document.querySelectorAll(".mdma").forEach((g) => g.onclick = () => { S.sel = g.dataset.dma; renderQueue(S.queue); loadDetail(S.sel); renderMap(); });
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
  $("#scenarioBtns").innerHTML = Object.entries(sc.scenarios).map(([k, v]) => `<div class="scen"><button class="btn sm" data-scen="${k}">Replay ${k}</button><div class="d"><b>${esc(v.name)}</b><br>${esc(v.expect)}</div>${sc.replayed.includes(k) ? '<span class="ok small">✓ replayed</span>' : ""}</div>`).join("");
  document.querySelectorAll("[data-scen]").forEach((b) => b.onclick = async () => {
    b.disabled = true;
    try { const r = await api(`/api/scenarios/${b.dataset.scen}/replay`, { method: "POST" });
      $("#scenarioResult").textContent = `Scenario ${r.scenario}: ${r.name}\nas_of ${r.as_of}\n` + r.ingest.map((i) => `ingest ${i.entity || "json"}: ${i.accepted} accepted, ${i.rejected} rejected`).join("\n") + "\n\nRank changes:\n" +
        r.changes.map((c) => `${c.dma_id}: #${c.before.rank ?? "–"} → #${c.after.rank}  score ${c.before.score ?? "–"} → ${c.after.score}  conf ${c.before.band ?? "–"} → ${c.after.band}  [${c.after.hypotheses.join(", ")}] → ${c.after.action}`).join("\n");
      toast(`Scenario ${r.scenario} replayed`); await refresh(); renderSystem();
    } catch (e) { toast(esc(e.message), true); } finally { b.disabled = false; }
  });
  $("#healthBox").textContent = JSON.stringify(ready, null, 1);
  const f = sys.faults; $("#fModel").checked = f.model_down; $("#fDb").checked = f.db_down;
  document.querySelectorAll(".fRole").forEach((c) => c.checked = f.roles_down.includes(c.value));
  const mm = sys.model_metrics;
  $("#modelBox").innerHTML = mm ? `<table><tr><td>CV ROC-AUC (5-fold)</td><td><b>${mm.cv_auc}</b></td></tr><tr><td>CV PR-AUC</td><td>${mm.cv_pr_auc}</td></tr><tr><td>Brier</td><td>${mm.cv_brier}</td></tr><tr><td>Baseline: night-flow z only</td><td class="warn-t">${mm.baseline_nf_z_only_auc}</td></tr><tr><td>Episodes</td><td>${mm.n_episodes}</td></tr></table>
    <h3>Per-condition mean P(loss)</h3><table>${Object.entries(mm.per_kind).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${v.mean_p_loss}</td><td class="small muted">acc ${v["accuracy@0.5"]}</td></tr>`).join("")}</table>
    <h3>Top features (gain)</h3><div class="small">${Object.entries(sys.model_feature_importance || {}).slice(0, 8).map(([k, v]) => `${esc(k)} ${Math.round(v)}`).join(" · ")}</div>` : "model unavailable";
  $("#eventsBox").innerHTML = ev.map((e) => `<div>${esc(e.ts.slice(11, 19))} <b>${esc(e.kind)}</b> ${esc(e.kind === "fusion_decision" ? `${e.payload.dma_id} #${e.payload.rank} ${e.payload.score} conf ${e.payload.confidence} ${e.payload.action}` : e.payload.scenario || "")}</div>`).join("");
}
async function setFaults() {
  const body = { model_down: $("#fModel").checked, db_down: $("#fDb").checked, roles_down: [...document.querySelectorAll(".fRole:checked")].map((c) => c.value) };
  try { await api("/api/admin/faults", { method: "POST", body: JSON.stringify(body) }); toast("Fault state updated"); } catch (e) { toast(esc(e.message), true); }
  await refresh();
}
["#fModel", "#fDb"].forEach((s) => $(s).onchange = setFaults); document.querySelectorAll(".fRole").forEach((c) => c.onchange = setFaults);
$("#resetBtn").onclick = async () => { if (!confirm("Reset to baseline? All replayed scenarios and case changes are cleared.")) return; await api("/api/reset", { method: "POST" }); toast("Baseline reloaded"); S.sel = null; await refresh(); renderSystem(); };
$("#holdoutBtn").onclick = async () => { const r = await api("/api/holdout-selftest", { method: "POST" }); $("#scenarioResult").textContent = "Holdout self-test (ground truth used offline only)\n" + r.results.map((x) => `${x.dma_id}: night flow ${x.night_flow_kl_h} (${x.nf_uplift_pct > 0 ? "+" : ""}${x.nf_uplift_pct}%) → P(loss)=${fmt(x.model_p_loss, 3)} predicted=${x.predicted} truth=${x.ground_truth} ${x.correct ? "✓" : "✗"}`).join("\n") + `\naccuracy ${r.accuracy}`; };
$("#invalidBtn").onclick = async () => { const r = await api("/api/selftest/invalid-ingest", { method: "POST" }); $("#scenarioResult").textContent = `invalid_ingest.csv → accepted ${r.accepted}, rejected ${r.rejected}\n` + r.rejections.map((x) => `row ${x.row}: ${x.errors.join("; ")}`).join("\n"); };

// ------------------------------------------------------------------ refresh loop
async function refresh() {
  try {
    const q = await api("/api/queue");
    S.queue = q; renderTop(q); renderQueue(q);
    $("#dispatchMini").innerHTML = q.dispatch_plan ? dispatchHTML(q.dispatch_plan) : `<div class="small muted">unavailable (read-only snapshot)</div>`;
    if (!S.sel && q.items.length) { S.sel = q.items[0].dma_id; loadDetail(S.sel); }
    if (S.tab === "command" && !q.cached) renderMap().catch(() => {});
  } catch (e) { $("#banner").className = "banner red"; $("#banner").textContent = "API unreachable: " + e.message + " (retrying)"; }
}
function refreshTab() {
  const f = { cases: renderCases, reports: renderReports, dispatch: renderDispatch, ingest: renderIngest, system: renderSystem }[S.tab];
  if (f) f().catch((e) => toast(esc(e.message), true));
}
// deep links: #dma=DMA-DHN-003&tab=cases (handy during the live demo)
const HASH = Object.fromEntries(location.hash.slice(1).split("&").filter(Boolean).map((kv) => kv.split("=")));
if (HASH.dma) S.sel = decodeURIComponent(HASH.dma);
if (HASH.tab) { const b = document.querySelector(`[data-tab="${HASH.tab}"]`); if (b) setTimeout(() => b.click(), 0); }
if (S.sel) loadDetail(S.sel);
let lastVer = null;
setInterval(async () => { await refresh(); if (S.queue && S.queue.data_version !== lastVer) { lastVer = S.queue.data_version; if (S.sel && S.tab === "command") loadDetail(S.sel); if (S.tab !== "command") refreshTab(); } }, 5000);
refresh();
