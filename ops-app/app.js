/* ClaimDesk ops app — vanilla JS. Calls /api on this origin; server.js forwards to the backend. */
const API = "/api";

const REVIEW = ["NEW", "MANUAL_REVIEW", "SENIOR_REVIEW", "REJECT_RECOMMENDED"];          // 48h SLA (S3)
const WAITING = ["DOCS_PENDING", "CUSTOMER_CONFIRMATION_PENDING"];                      // ball with the customer
const NEEDS_ACTION = [...REVIEW, ...WAITING];
const APPROVED = ["FAST_TRACK_APPROVED", "APPROVED"];
const CLOSED = ["REJECTED", "AUTO_CLOSED", "WITHDRAWN"];
const DECIDED = [...APPROVED, "SETTLED", ...CLOSED];
const FLAG_TOOLTIPS = {
  EARLY_CLAIM: "Incident less than 15 days after the policy start date.",
  LATE_INTIMATION: "Reported more than 7 days after the incident.",
  DUPLICATE_SUSPECTED: "Another claim on the same policy with an incident date within 3 days.",
  TOTAL_LOSS_CANDIDATE: "Gross estimate is over 75% of the IDV.",
  HIGH_VALUE: "Estimated payout over ₹1,00,000.",
  ZERO_DEP_EXHAUSTED: "Zero-dep already used on 2 approved claims this policy year.",
  NCB_ADVISORY: "Payout is smaller than the no-claim bonus the customer would lose.",
  POLICY_INACTIVE: "Incident date is outside the policy period.",
  EXCLUSION: "An exclusion applies (licence, alcohol, commercial use, or wear and tear).",
};
const RISK_FLAGS = ["EARLY_CLAIM", "LATE_INTIMATION", "DUPLICATE_SUSPECTED"];
const REVIEW_SLA_H = 48;   // S3: review over 48h → breach
const DOCS_CLOSE_H = 15 * 24;  // S2: docs pending ~15 days → auto-close
const SOON_HOURS = 12;     // "breaches in Xh" turns red inside this window
const DOCS_BY_TYPE = {
  accident: ["RC", "DRIVING_LICENCE", "REPAIR_ESTIMATE", "PHOTOS"],
  theft: ["RC", "DRIVING_LICENCE", "FIR", "BOTH_KEYS"],
  flood: ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
  glass: ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
  fire: ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
};
const PARTS = ["plastic", "rubber", "fibreglass", "glass", "paint", "metal", "labour"];
// Only these two may act on car claims. The backend enforces the same rule (403 for anyone else).
const CAR_SURVEYORS = new Set(["Aayush", "Vaibhav"]);

// The ranking. First match wins; the same table is shown on the queue page ("How we rank").
const PRIORITIES = [
  { r: 1, cls: "p1", label: "Overdue", sub: "review past 48h" },
  { r: 2, cls: "p2", label: "Due soon", sub: "breaches within 12h" },
  { r: 3, cls: "p3", label: "High stakes", sub: "theft · total loss · > ₹1L" },
  { r: 4, cls: "p4", label: "Risk check", sub: "reject advised · fraud signal" },
  { r: 5, cls: "p5", label: "Ready to decide", sub: "manual review · to price" },
  { r: 6, cls: "p6", label: "Waiting on customer", sub: "docs · NCB choice" },
];

let claims = [];
let tab = "needs";
let lane = null;          // clicked priority lane filter (1–6) or null
let selected = null;
let surveyors = [];
let me = localStorage.getItem("surveyor") || "Aayush";

const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = s => String(s || "").replaceAll("_", " ").toLowerCase();
const cap = s => s ? s[0].toUpperCase() + s.slice(1) : s;
const inr = n => (n == null ? "—" : "₹" + Math.round(n).toLocaleString("en-IN"));
const hoursSince = ts => (Date.now() - new Date(ts.replace(" ", "T"))) / 36e5;
const niceTs = ts => ts.replace("T", " ").slice(0, 16);
const canAct = () => CAR_SURVEYORS.has(me);
const awaitingPricing = c => c.claim_type !== "theft" && !(c.estimate || []).length;

function toast(msg) {
  const t = $("toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(toast.t);
  toast.t = setTimeout(() => t.classList.add("hidden"), 2600);
}

async function api(path, body) {
  let r;
  try {
    r = await fetch(API + path, body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
  } catch {
    throw new Error("Backend not reachable. Is the API running on :8000?");
  }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Request failed — check the fields.");
  return data;
}

// ---------- views ----------
function show(view) {
  ["home", "queue", "log", "copilot"].forEach(v => {
    $(`view-${v}`).classList.toggle("hidden", view !== v);
    const nav = $(`nav-${v}`);
    if (nav) nav.classList.toggle("active", view === v);
  });
  if (view === "queue") { closeDetail(false); refresh(); }
  if (view === "home") refresh();
  if (view === "log") loadAuditLog();
  if (view === "copilot") loadCopilotLog();
  window.scrollTo({ top: 0 });
}

// ---------- audit log: every event on every claim, newest first ----------
async function loadAuditLog() {
  const wrap = $("log-wrap");
  wrap.innerHTML = `<div class="empty">Loading…</div>`;
  try {
    const { claims } = await api("/claims");
    const details = await Promise.all(claims.map(c =>
      api(`/claims/${encodeURIComponent(c.claim_id)}`).catch(() => null)));
    const rows = details.flatMap((d, i) => d
      ? d.events.map(e => ({ ...e, claim_id: claims[i].claim_id, policy_no: claims[i].policy_no }))
      : []);
    rows.sort((a, b) => b.at.localeCompare(a.at));
    window._auditRows = rows;
    renderAuditLog();
  } catch (e) {
    wrap.innerHTML = `<div class="empty">⚠ ${esc(e.message)}</div>`;
  }
}

function renderAuditLog() {
  const who = $("log-filter").value;
  const rows = (window._auditRows || []).filter(e =>
    !who || e.actor === who || e.actor === `ops:${who}`);
  const wrap = $("log-wrap");
  if (!rows.length) {
    wrap.innerHTML = `<div class="empty">${who ? `No actions by ${esc(who)} yet.` : "Nothing logged yet."}</div>`;
    return;
  }
  wrap.innerHTML = `<table class="queue">
    <thead><tr><th>When</th><th>Who</th><th>Claim</th><th>Change</th><th>Note</th></tr></thead>
    <tbody>${rows.map(e => `<tr onclick="show('queue');openDetail('${e.claim_id}')" title="Open ${e.claim_id}">
      <td class="muted nowrap">${esc(niceTs(e.at))}</td>
      <td>${esc(e.actor.replace("ops:", ""))}</td>
      <td><b>${e.claim_id}</b><div class="muted sm">${esc(e.policy_no)}</div></td>
      <td>${e.action === "CREATED" ? "Claim filed" : e.to_status ? `${fmt(e.from_status || "—")} → <b>${fmt(e.to_status)}</b>` : fmt(e.action)}</td>
      <td class="muted">${e.note ? esc(e.note.length > 110 ? e.note.slice(0, 110) + "…" : e.note) : "—"}</td>
    </tr>`).join("")}</tbody></table>`;
}

// ---------- surveyors ----------
async function loadSurveyors() {
  try { surveyors = (await api("/surveyors")).surveyors; } catch { surveyors = []; }
  if (!surveyors.some(s => s.name === me)) me = "Aayush";
  renderPeople();
}

function renderPeople() {
  $("people").innerHTML = surveyors.map(s => {
    const car = CAR_SURVEYORS.has(s.name);
    return `<button class="person ${s.name === me ? "on" : ""} ${car ? "" : "locked"}" onclick="pickSurveyor('${s.name}')">
      <span class="avatar">${s.name[0]}</span>
      <span class="ptext"><span class="pname">${esc(s.name)}</span>
      <span class="pline">${car ? "Car insurance surveyor" : "Health insurance only"}</span>
      <span class="badge ${car ? "" : "lock"}">${car ? "✓ Can act on claims" : "🔒 View only"}</span></span>
    </button>`;
  }).join("");
  const s = surveyors.find(x => x.name === me);
  $("role-note").innerHTML = canAct()
    ? `<b>${esc(me)}</b> is verified for car claims — can approve, reject, price quotations, request documents and add notes.`
    : `<b>${esc(me)}</b> is a health insurance surveyor, not verified for car claims. ${esc(me)} can look through the queue to learn it, but every action is locked — only Aayush and Vaibhav can decide car claims.`;
  $("who-chip").innerHTML = `<span class="avatar sm">${me[0]}</span>${esc(me)}${canAct() ? "" : " · view only"}`;
  $("who-chip").classList.toggle("locked", !canAct());
  const banner = $("viewonly-banner");
  banner.classList.toggle("hidden", canAct());
  banner.innerHTML = s && !canAct()
    ? `🔒 <b>View only.</b> ${esc(me)} is a health insurance surveyor — car claims can only be decided by Aayush or Vaibhav. <button class="linkish" onclick="show('home')">Switch surveyor</button>`
    : "";
}

function pickSurveyor(name) {
  me = name;
  localStorage.setItem("surveyor", name);
  renderPeople();
  if (selected) openDetail(selected.claim_id);  // re-draw so locks match the new surveyor
}

// ---------- data ----------
async function refresh() {
  try {
    claims = (await api("/claims")).claims;
  } catch (e) {
    $("table-wrap").innerHTML = `<div class="empty">⚠ ${esc(e.message)}</div>`;
    return;
  }
  renderStats();
  renderLanes();
  renderTabs();
  renderTable();
}

/** Hours left on the clock that matters for this status (null = no clock). */
function slaLeft(c) {
  if (REVIEW.includes(c.status)) return REVIEW_SLA_H - hoursSince(c.status_updated_at);
  if (c.status === "DOCS_PENDING") return DOCS_CLOSE_H - hoursSince(c.status_updated_at);
  return null;
}

function grossOf(c) { return (c.estimate || []).reduce((s, l) => s + (l.amount_inr || 0), 0); }
/** Money at stake for sorting: approved amount, else the number in the engine's reason, else gross. */
function payoutOf(c) {
  if (c.approved_amount_inr != null) return c.approved_amount_inr;
  const m = /payout ₹([\d,]+)/.exec(c.engine_reason || "");
  return m ? parseInt(m[1].replaceAll(",", ""), 10) : grossOf(c);
}

/** The ranking (first match wins) — see PRIORITIES and the legend on the page. */
function priorityOf(c) {
  if (!NEEDS_ACTION.includes(c.status)) return null;
  const left = slaLeft(c);
  const P = n => PRIORITIES[n - 1];
  if (REVIEW.includes(c.status) && left <= 0) return P(1);
  if (REVIEW.includes(c.status) && left <= SOON_HOURS) return P(2);
  if (c.status === "SENIOR_REVIEW") return P(3);
  if (c.status === "REJECT_RECOMMENDED" || (REVIEW.includes(c.status) && RISK_FLAGS.some(f => (c.flags || []).includes(f)))) return P(4);
  if (REVIEW.includes(c.status)) return P(5);
  return P(6);
}

function renderStats() {
  const needs = claims.filter(c => NEEDS_ACTION.includes(c.status));
  const breached = needs.filter(c => (priorityOf(c) || {}).r === 1).length;
  const soon = needs.filter(c => (priorityOf(c) || {}).r === 2).length;
  const toPrice = claims.filter(c => REVIEW.includes(c.status) && awaitingPricing(c)).length;
  const waiting = claims.filter(c => WAITING.includes(c.status)).length;
  const approved = claims.filter(c => APPROVED.includes(c.status)).length;
  $("stats").innerHTML = [
    ["Needs action", needs.length, "in the queue right now", ""],
    ["SLA breached", breached, soon ? `${soon} more breach within ${SOON_HOURS}h` : "past the 48h review window", breached ? "breach" : ""],
    ["Quotations to price", toPrice, "garage quotes waiting for a surveyor", ""],
    ["Waiting on customer", waiting, "documents or NCB choice", ""],
    ["Approved, not settled", approved, "repairs in progress", ""],
  ].map(([k, v, sub, cls]) => `<div class="stat ${cls}" onclick="show('queue')"><span class="sv">${v}</span><b>${k}</b><span class="ss">${sub}</span></div>`).join("");
}

// ---------- priority lanes (counts per priority; click to filter) ----------
function renderLanes() {
  const needs = claims.filter(c => NEEDS_ACTION.includes(c.status));
  $("lanes").innerHTML = PRIORITIES.map(p => {
    const n = needs.filter(c => priorityOf(c).r === p.r).length;
    return `<button class="lane ${p.cls} ${lane === p.r ? "on" : ""} ${n ? "" : "zero"}" onclick="pickLane(${p.r})" title="Show only ${p.label}">
      <span class="lane-top"><span class="pbadge ${p.cls}">P${p.r}</span><span class="lane-n">${n}</span></span>
      <b>${p.label}</b><span class="lane-sub">${p.sub}</span></button>`;
  }).join("");
}

function pickLane(r) {
  lane = lane === r ? null : r;
  if (lane) tab = "needs";
  renderLanes(); renderTabs(); renderTable();
}

// ---------- tabs ----------
function tabClaims(t) {
  if (t === "needs") return claims.filter(c => NEEDS_ACTION.includes(c.status));
  if (t === "pricing") return claims.filter(c => REVIEW.includes(c.status) && awaitingPricing(c));
  if (t === "approved") return claims.filter(c => APPROVED.includes(c.status));
  if (t === "closed") return claims.filter(c => CLOSED.includes(c.status));
  if (t === "all") return claims.slice();
  return claims.filter(c => c.status === t);
}

function sortClaims(list) {
  const how = $("sort").value;
  const pr = c => (priorityOf(c) || { r: 9 }).r;
  const sla = c => slaLeft(c) ?? 1e9;
  const cmp = {
    priority: (a, b) => pr(a) - pr(b) || sla(a) - sla(b) || payoutOf(b) - payoutOf(a),
    sla: (a, b) => sla(a) - sla(b) || pr(a) - pr(b),
    payout: (a, b) => payoutOf(b) - payoutOf(a),
    newest: (a, b) => b.reported_at.localeCompare(a.reported_at),
  }[how];
  return list.sort(cmp);
}

function renderTabs() {
  const tabs = [["needs", "Needs action"], ["pricing", "To price"], ["DOCS_PENDING", "Docs pending"], ["MANUAL_REVIEW", "Manual review"],
    ["SENIOR_REVIEW", "Senior review"], ["CUSTOMER_CONFIRMATION_PENDING", "Customer to confirm"],
    ["approved", "Approved"], ["SETTLED", "Settled"], ["closed", "Closed"], ["all", "All"]];
  $("tabs").innerHTML = tabs.map(([id, label]) => {
    const list = tabClaims(id);
    const breached = id === "all" ? 0 : list.filter(c => (priorityOf(c) || {}).r === 1).length;
    return `<button class="${tab === id ? "active" : ""}" onclick="tab='${id}';lane=null;renderLanes();renderTabs();renderTable()">
      ${label} <span class="count">${list.length}</span>${breached ? `<span class="count breach" title="SLA breached">${breached} late</span>` : ""}</button>`;
  }).join("");
}

// ---------- queue table ----------
function slaCell(c) {
  if (WAITING.includes(c.status)) {
    const d = Math.floor(hoursSince(c.status_updated_at) / 24);
    const left = slaLeft(c);
    return `<span class="muted">waiting ${d ? d + "d" : "<1d"}${left !== null ? ` · auto-close in ${Math.max(0, Math.round(left / 24))}d` : ""}</span>`;
  }
  const left = slaLeft(c);
  if (left === null) return `<span class="muted">—</span>`;
  const h = Math.abs(Math.round(left));
  const txt = h >= 48 ? `${Math.round(h / 24)}d` : `${h}h`;
  if (left <= 0) return `<span class="sla-red">⚠ breached ${txt} ago</span>`;
  if (left <= SOON_HOURS) return `<span class="sla-red">breaches in ${txt}</span>`;
  return `<span>due in ${txt}</span>`;
}

function rowChips(c) {
  const chips = [];
  if (REVIEW.includes(c.status) && awaitingPricing(c)) chips.push(`<span class="chip strong">Quotation to price${c.has_quotation ? " 📄" : ""}</span>`);
  (c.flags || []).forEach(f => chips.push(`<span class="chip" title="${esc(FLAG_TOOLTIPS[f] || "")}">${fmt(f)}</span>`));
  return chips.join("");
}

function renderTable() {
  const q = ($("search").value || "").trim().toLowerCase();
  const type = $("type-filter").value;
  let rows = tabClaims(tab).filter(c => (!q ||
    [c.claim_id, c.policy_no, c.holder_first_name, c.make_model, c.claim_type, c.status, ...(c.flags || [])].join(" ").toLowerCase().includes(q))
    && (!type || c.claim_type === type)
    && (!lane || (priorityOf(c) || {}).r === lane));
  rows = sortClaims(rows);
  const wrap = $("table-wrap");
  if (!rows.length) {
    wrap.innerHTML = `<div class="empty"><b>${q || type || lane ? "No claims match these filters." : "Nothing here — the queue is clear."}</b>${q || type || lane ? `<br><button class="linkish" onclick="clearFilters()">Clear filters</button>` : ""}</div>`;
    return;
  }
  const grouped = $("sort").value === "priority" && ["needs", "pricing", "DOCS_PENDING", "MANUAL_REVIEW", "SENIOR_REVIEW", "CUSTOMER_CONFIRMATION_PENDING"].includes(tab);
  let lastR = null;
  const body = rows.map(c => {
    const pr = priorityOf(c);
    let head = "";
    if (grouped && pr && pr.r !== lastR) {
      lastR = pr.r;
      const n = rows.filter(x => (priorityOf(x) || {}).r === pr.r).length;
      head = `<tr class="group ${pr.cls}"><td colspan="6"><span class="pbadge ${pr.cls}">P${pr.r}</span> <b>${pr.label}</b> <span class="muted">· ${n} claim${n > 1 ? "s" : ""} · ${pr.sub}</span></td></tr>`;
    }
    const pay = payoutOf(c);
    return head + `<tr class="row ${pr && pr.r === 1 ? "stale" : ""}" onclick="openDetail('${c.claim_id}')">
      <td>${pr ? `<span class="pbadge ${pr.cls}" title="${pr.label}">P${pr.r}</span>` : `<span class="muted">—</span>`}</td>
      <td><b class="cid">${c.claim_id}</b><div class="sm"><b>${cap(c.claim_type)}</b></div><div class="muted sm">${esc(c.holder_first_name)} · ${esc(c.make_model)}</div></td>
      <td><span class="status-chip s-${c.status}">${fmt(c.status)}</span></td>
      <td class="verdict">${c.engine_reason ? esc(c.engine_reason) : `<span class="muted">—</span>`}<div class="chips">${rowChips(c)}</div></td>
      <td class="num">${REVIEW.includes(c.status) && awaitingPricing(c) ? `<span class="muted">to price</span>` : inr(pay)}</td>
      <td class="nowrap">${slaCell(c)}</td>
    </tr>`;
  }).join("");
  wrap.innerHTML = `<table class="queue">
    <thead><tr><th>Priority</th><th>Claim</th><th>Status</th><th>Engine verdict</th><th class="num">Payout</th><th>SLA</th></tr></thead>
    <tbody>${body}</tbody></table>`;
}

function clearFilters() {
  $("search").value = ""; $("type-filter").value = ""; lane = null;
  renderLanes(); renderTable();
}

// ---------- detail ----------
let garagesCache = null;
async function openDetail(claimId, opts = {}) {
  try {
    const c = await api(`/claims/${claimId}`);
    const [pol, gars, outbox] = await Promise.all([
      api(`/policies/${c.policy_no}`),
      garagesCache ? Promise.resolve(garagesCache) : api("/garages").then(r => (garagesCache = r.garages)),
      api(`/notifications?claim_id=${encodeURIComponent(claimId)}`).then(r => r.notifications).catch(() => []),
    ]);
    const preview = await api("/payout-preview", { policy_no: c.policy_no, claim_type: c.claim_type, incident_date: c.incident_date, estimate: c.estimate }).catch(() => null);
    selected = { ...c, pol, preview };
    const gar = gars.find(g => g.garage_id === c.garage_id);
    const quote = (c.attachments || []).find(a => a.kind === "QUOTATION");
    const req = DOCS_BY_TYPE[c.claim_type] || [];
    const docsHtml = req.map(d => c.documents_submitted.includes(d)
      ? `<span class="doc have">✓ ${fmt(d)}</span>` : `<span class="doc missing">✗ ${fmt(d)} missing</span>`).join("");
    const ncb = Math.round((pol.ncb_percent * pol.base_od_premium_inr) / 100);
    const pr = priorityOf(c);
    const garageText = gar ? `${esc(gar.name)} · ${esc(gar.city)}${gar.phone ? ` · ${esc(gar.phone)}` : ""}`
      : c.garage_id === "OTHER" ? `Another garage${quote ? `: ${esc(quote.issuer)}` : ""} (not in our list)` : c.garage_id === "NONE" ? "No garage (theft)" : esc(c.garage_id);

    $("queue-view").classList.add("hidden");
    const dv = $("detail-view");
    dv.classList.remove("hidden");
    dv.innerHTML = `
      <button class="linkish back" onclick="closeDetail()">← Back to queue</button>
      <div class="d-head">
        <div>
          <h2>${pr ? `<span class="pbadge ${pr.cls}">P${pr.r} · ${pr.label}</span>` : ""} ${c.claim_id} <span class="status-chip s-${c.status}">${fmt(c.status)}</span></h2>
          <div class="d-sub">${esc(pol.holder_first_name)} · ${esc(pol.vehicle.make_model)} · ${cap(c.claim_type)} on ${c.incident_date} · reported ${niceTs(c.reported_at)} · ${slaCell(c)}</div>
        </div>
        <div class="d-flags">${c.flags.map(f => `<span class="chip" title="${esc(FLAG_TOOLTIPS[f] || "")}">${fmt(f)} ⓘ</span>`).join("")}</div>
      </div>
      ${c.engine_reason ? `<div class="engine"><span class="engine-k">Engine verdict</span>${esc(c.engine_reason)}</div>` : ""}
      <div class="d-grid">
        <div class="d-main">
          <div class="box copilot" id="copilot-box"></div>
          <div class="box">
            <h3>What the customer told us</h3>
            <p class="desc">“${esc(c.description || "No description")}”</p>
            <p class="muted">Licence ${c.declarations.driver_had_valid_licence ? "✓ valid" : "✗ not valid"} · Alcohol/drugs ${c.declarations.alcohol_involved ? "✗ yes" : "✓ no"} · Commercial use ${c.declarations.commercial_use ? "✗ yes" : "✓ no"}</p>
          </div>
          <div class="box" id="estimate-box"></div>
          <div class="two">
            <div class="box">
              <h3>Policy & vehicle</h3>
              <p><b>${esc(pol.holder_first_name)}</b> · ${esc(pol.vehicle.make_model)} · ${esc(pol.vehicle.reg_no)}</p>
              <p>${pol.policy_no} · ${pol.start_date} → ${pol.end_date}</p>
              <p>IDV ${inr(pol.idv_inr)} · ${pol.zero_dep_addon ? "zero-dep ✓" : "no zero-dep"}</p>
              <p>NCB ${pol.ncb_percent}% — ${inr(ncb)} at stake</p>
              <p>Garage: ${garageText} ${gar ? `<span class="chip ${gar.network ? "strong" : ""}">${gar.network ? "network · cashless" : "non-network"}</span>` : ""}</p>
            </div>
            <div class="box">
              <h3>Documents</h3>
              <div class="docs">${docsHtml}</div>
              ${quote ? `<p class="quote-link">📄 <a href="${quote.url}" target="_blank" rel="noopener">${esc(quote.filename)}</a> <span class="muted">from ${esc(quote.issuer)} · ${Math.max(1, Math.round(quote.size_bytes / 1024))} KB</span></p>` : ""}
            </div>
          </div>
        </div>
        <div class="d-side">
          <div class="box actions" id="actions"></div>
          <div class="box">
            <h3>Audit trail</h3>
            <ul class="timeline">${c.events.slice().reverse().map(e => `<li>
              <div class="t-at">${niceTs(e.at)} · <b>${esc(e.actor.replace("ops:", ""))}</b></div>
              <div>${e.action === "CREATED" ? "Claim filed" : e.action === "NOTE" ? "Note"
                : e.to_status ? `${fmt(e.from_status || "—")} → <b>${fmt(e.to_status)}</b>` : fmt(e.action)}${e.note ? ` · “${esc(e.note)}”` : ""}</div>
            </li>`).join("")}</ul>
          </div>
          <div class="box">
            <h3>Outbox · messages queued</h3>
            <ul class="timeline">${outbox.map(n => `<li>
              <div class="t-at">${niceTs(n.created_at)} · ${n.template} → ${n.to_role.replace("_", " ")}</div>
              <div>${esc(n.message)}</div></li>`).join("") || `<li class="muted">Nothing sent yet.</li>`}</ul>
            <p class="muted sm">Rejections are never queued by the engine — only after a person rejects with a written reason.</p>
          </div>
        </div>
      </div>`;
    renderEstimate(awaitingPricing(c) && !DECIDED.includes(c.status));
    renderActions();
    if (opts.keepCopilot) renderCopilot(); else { loadCopilot(c); window.scrollTo({ top: 0 }); }
  } catch (e) {
    toast(e.message);
  }
}

// ---------- estimate: read-only breakdown, or the surveyor prices the garage's quotation ----------
function renderEstimate(editing) {
  const c = selected;
  const box = $("estimate-box");
  const quote = (c.attachments || []).find(a => a.kind === "QUOTATION");
  if (!editing) {
    const p = c.preview;
    const gross = grossOf(c);
    box.innerHTML = `<div class="box-head"><h3>Estimate & payout${gross ? ` · gross ${inr(gross)}` : ""}</h3>
        ${!DECIDED.includes(c.status) && c.claim_type !== "theft" && canAct() ? `<button class="btn btn-ghost btn-sm" onclick="renderEstimate(true)">Edit lines</button>` : ""}</div>
      ${p && p.lines.length ? `<table class="est"><thead><tr><th>Item</th><th>Part</th><th class="num">Amount</th><th class="num">Depr.</th><th class="num">Payable</th></tr></thead><tbody>
        ${p.lines.map(l => `<tr title="${esc(l.why)}"><td>${esc(l.item)}</td><td>${l.part_type}</td><td class="num">${inr(l.amount_inr)}</td><td class="num">${l.dep_rate ? "−" + Math.round(l.dep_rate * 100) + "%" : "0%"}</td><td class="num"><b>${inr(l.payable_inr)}</b></td></tr>`).join("")}
        </tbody></table>`
        : `<p class="muted">${c.claim_type === "theft" ? `Theft: IDV ${inr(c.pol.idv_inr)} − ₹1,000 deductible.` : "No estimate lines yet."}</p>`}
      ${p ? `<p class="payable">Payable ${inr(p.payable_inr)} <span class="muted">· ${esc(p.why_summary)}</span></p>` : ""}
      ${c.approved_amount_inr != null ? `<p class="payable">Approved ${inr(c.approved_amount_inr)}</p>` : ""}`;
    return;
  }
  const lines = c.estimate.length ? c.estimate : [{ item: "", part_type: "plastic", amount_inr: "" }];
  box.innerHTML = `<div class="box-head"><h3>Price the garage's quotation</h3></div>
    <p class="muted">The customer never types prices. Read the quotation and enter its lines; the engine then runs R4–R8 again on the real payout${c.estimate.length ? "" : " (fast track, NCB advice to the customer, senior or manual review)"}.</p>
    ${quote ? (quote.content_type.startsWith("image/")
      ? `<a href="${quote.url}" target="_blank" rel="noopener"><img class="quote-img" src="${quote.url}" alt="Garage quotation"></a>`
      : `<iframe class="quote-pdf" src="${quote.url}" title="Garage quotation"></iframe>`)
      + `<p class="sm muted">From <b>${esc(quote.issuer)}</b> · <a href="${quote.url}" target="_blank" rel="noopener">open full size</a> — check the garage's name is on it.</p>`
      : `<p class="note">No quotation file uploaded — use the repair estimate the garage sent.</p>`}
    <div id="price-lines">${lines.map(lineRow).join("")}</div>
    <button class="btn btn-ghost btn-sm" onclick="addPriceLine()">+ Add line</button>
    <div id="price-preview" class="price-preview"></div>
    <textarea id="price-comment" rows="2" maxlength="350" placeholder="Comment for the audit trail (optional)"></textarea>
    <div class="row-btns">
      <button class="btn" onclick="savePricing()" ${canAct() ? "" : "disabled"}>${canAct() ? "Save lines & re-run engine" : "🔒 Locked for " + esc(me)}</button>
      ${c.estimate.length ? `<button class="btn btn-ghost" onclick="renderEstimate(false)">Cancel</button>` : ""}
    </div>
    <p class="err" id="price-err"></p>`;
  box.querySelectorAll("input,select").forEach(el => el.addEventListener("input", debouncedPricePreview));
  if (!canAct()) box.querySelectorAll("input,select,textarea,button").forEach(el => { el.disabled = true; });  // view only
  pricePreview();
}

function lineRow(l) {
  return `<div class="pline">
    <input class="p-item" placeholder="Item, e.g. Rear bumper" value="${esc(l.item)}">
    <select class="p-part">${PARTS.map(p => `<option ${p === l.part_type ? "selected" : ""}>${p}</option>`).join("")}</select>
    <input class="p-amt" type="number" min="0" step="100" placeholder="₹" value="${l.amount_inr}">
    <button class="x" title="Remove line" onclick="this.parentElement.remove();pricePreview()">✕</button></div>`;
}

function addPriceLine() {
  $("price-lines").insertAdjacentHTML("beforeend", lineRow({ item: "", part_type: "plastic", amount_inr: "" }));
  const row = $("price-lines").lastElementChild;
  row.querySelectorAll("input,select").forEach(el => el.addEventListener("input", debouncedPricePreview));
  row.querySelector(".p-item").focus();
}

function priceLines() {
  return [...document.querySelectorAll("#price-lines .pline")].map(r => ({
    item: r.querySelector(".p-item").value.trim() || "Repair item",
    part_type: r.querySelector(".p-part").value,
    amount_inr: parseInt(r.querySelector(".p-amt").value || "0", 10),
  })).filter(l => l.amount_inr > 0);
}

let priceSeq = 0;
const debouncedPricePreview = (() => { let t; return () => { clearTimeout(t); t = setTimeout(pricePreview, 250); }; })();
async function pricePreview() {
  const box = $("price-preview");
  if (!box) return;
  const lines = priceLines();
  if (!lines.length) { box.innerHTML = `<span class="muted">Payout appears here as you type.</span>`; return; }
  const seq = ++priceSeq;
  try {
    const p = await api("/payout-preview", { policy_no: selected.policy_no, claim_type: selected.claim_type, incident_date: selected.incident_date, estimate: lines });
    if (seq !== priceSeq) return;
    const ncb = Math.round((selected.pol.ncb_percent * selected.pol.base_od_premium_inr) / 100);
    box.innerHTML = `${p.lines.map(l => `<div class="pp"><span>${esc(l.item)} <span class="muted">${inr(l.amount_inr)} ${l.dep_rate ? "−" + Math.round(l.dep_rate * 100) + "%" : ""}</span></span><span>${inr(l.payable_inr)}</span></div>`).join("")}
      <div class="pp muted"><span>Deductible</span><span>−${inr(p.deductible)}</span></div>
      <div class="pp total"><span>Payable</span><span>${inr(p.payable_inr)}</span></div>
      <div class="sm muted">${RISK_FLAGS.some(f => selected.flags.includes(f)) ? "This claim has an R5 flag (early, late or possible duplicate), so it stays in manual review — the payout above is what you'd approve."
        : p.payable_inr > 100000 ? "Over ₹1,00,000 → senior review (R4)."
        : ncb > 0 && p.payable_inr < ncb ? `Below the ${inr(ncb)} NCB at stake → the customer will get the honest NCB advice (R6).`
        : p.payable_inr <= 25000 ? "≤ ₹25,000 → fast track if the garage is in the network (R7), else manual review (R8)." : "Over ₹25,000 → manual review (R8)."}</div>`;
  } catch (e) { box.innerHTML = `<span class="err">${esc(e.message)}</span>`; }
}

async function savePricing() {
  const err = $("price-err");
  err.textContent = "";
  const lines = priceLines();
  if (!lines.length) { err.textContent = "Add at least one line with an amount."; return; }
  try {
    const c = await api(`/claims/${selected.claim_id}/estimate`, { surveyor: me, estimate: lines, comment: $("price-comment").value.trim() });
    toast(`Priced · engine says: ${fmt(c.status)}`);
    await openDetail(selected.claim_id);
    refresh();
  } catch (e) { err.textContent = e.message; }
}

// action → backend status + decision (1 approve / 0 reject); "note" only adds to the audit trail
const ACTIONS = [
  { id: "approve", label: "✓ Approve", status: "APPROVED", decision: 1 },
  { id: "reject", label: "✗ Reject", status: "REJECTED", decision: 0 },
  { id: "docs", label: "📄 Request docs", status: "DOCS_PENDING" },
  { id: "manual", label: "👀 Manual review", status: "MANUAL_REVIEW" },
  { id: "senior", label: "⬆ Senior review", status: "SENIOR_REVIEW" },
  { id: "settle", label: "₹ Mark settled", status: "SETTLED", decision: 1 },
  { id: "note", label: "✎ Note only" },
];
let action = "approve";

function renderActions() {
  const c = selected;
  const locked = !canAct();
  if (ACTIONS.find(x => x.id === action).status === c.status) action = "note";
  const a = ACTIONS.find(x => x.id === action);
  const suggested = c.approved_amount_inr ?? (c.preview && !awaitingPricing(c) ? c.preview.payable_inr : "");
  $("actions").innerHTML = `
    <h3>Your decision ${locked ? `<span class="lock-note">🔒 ${esc(me)} is view only</span>` : `<span class="muted">as ${esc(me)}</span>`}</h3>
    <div class="act-pick">${ACTIONS.map(x => `<button class="${x.id === action ? "on" : ""} ${x.id === "reject" ? "rej" : ""}"
       ${locked || x.status === c.status ? "disabled" : ""} onclick="keepDraftFields(()=>{action='${x.id}'})">${x.label}</button>`).join("")}</div>
    ${draftBanner()}
    ${action === "approve" ? `<label>Approved amount (₹)<input id="approve-amt" type="number" value="${suggested}" ${locked ? "disabled" : ""}></label>
      ${awaitingPricing(c) ? `<p class="sm note">Not priced yet — price the quotation first so the amount is backed by lines.</p>` : ""}` : ""}
    <textarea id="comment" rows="3" maxlength="350" ${locked ? "disabled" : ""}
      placeholder="${action === "reject" ? "Reason for rejection (required) — the customer will read this" : action === "note" ? "Note for the audit trail" : "Comment (optional, max 50 words)"}"></textarea>
    <button class="btn btn-wide ${action === "reject" ? "btn-rej" : ""}" ${locked ? "disabled" : ""} onclick="submitAction()">${locked ? "🔒 Locked for " + esc(me) : a.id === "note" ? "Add note" : "Confirm: " + a.label.replace(/^\S+\s/, "")}</button>
    <p class="err" id="act-err"></p>`;
}

// switch action without losing what was typed (comment, amount, customer message)
function keepDraftFields(fn) {
  const keep = { comment: $("comment").value, amt: $("approve-amt") && $("approve-amt").value, msg: $("cust-msg") && $("cust-msg").value };
  fn();
  renderActions();
  $("comment").value = keep.comment;
  if (keep.amt && $("approve-amt")) $("approve-amt").value = keep.amt;
  if (keep.msg != null && $("cust-msg")) $("cust-msg").value = keep.msg;
}

async function submitAction() {
  const err = $("act-err");
  err.textContent = "";
  const comment = $("comment").value.trim();
  const a = ACTIONS.find(x => x.id === action);
  const extra = draftFields();   // copilot draft in use → run id + edited customer message
  if (extra.error) { err.textContent = extra.error; return; }
  delete extra.error;
  try {
    if (a.id === "note") {
      if (!comment) { err.textContent = "Write the note first."; return; }
      await api(`/claims/${selected.claim_id}/note`, { surveyor: me, comment, ...(extra.copilot_run_id ? { copilot_run_id: extra.copilot_run_id } : {}) });
    } else {
      if (a.id === "reject" && !comment) { err.textContent = "A rejection needs a written reason — the customer will read it."; return; }
      const body = { status: a.status, surveyor: me, comment, ...extra };
      if (a.decision !== undefined) body.decision = a.decision;
      const amt = $("approve-amt") && $("approve-amt").value;
      if (a.id === "approve" && amt) body.approved_amount_inr = parseInt(amt, 10);
      await api(`/claims/${selected.claim_id}/status`, body);
    }
    copilotDraft = null;
    toast(a.id === "note" ? "Note added" : `${selected.claim_id} → ${fmt(a.status)}`);
    await openDetail(selected.claim_id);
    refresh();
  } catch (e) { err.textContent = e.message; }
}

function closeDetail(reload = true) {
  selected = null;
  stopCopilotPoll();
  copilotDraft = null;
  $("detail-view").classList.add("hidden");
  $("queue-view").classList.remove("hidden");
  if (reload) refresh();
}

async function resetDb() {
  if (!confirm("Reset the database to the original data kit?\n\nEvery other claim — including the synthetic demo claims and anything filed in the customer app — is removed for good.")) return;
  try { await api("/admin/reset", {}); toast("Database reset to the data kit"); } catch (e) { toast(e.message); }
  closeDetail();
}

// ---------- start ----------
const legend = $("rank-legend");
legend.open = localStorage.getItem("legendClosed") !== "1";
legend.addEventListener("toggle", () => localStorage.setItem("legendClosed", legend.open ? "0" : "1"));
loadSurveyors();
refresh();

// ---------- backend connection banner ----------
// If the API (or this app's /api forwarding) isn't up, say so plainly instead of
// letting lookups fail silently. Re-checks every 5s and hides itself once connected.
async function checkBackend() {
  let ok = false;
  try { const r = await fetch("/api/health"); ok = r.ok && (await r.json()).ok === true; } catch { ok = false; }
  let bar = document.getElementById("conn-bar");
  if (!bar) {
    bar = document.createElement("div");
    bar.id = "conn-bar";
    bar.className = "conn-bar hidden";
    bar.innerHTML = `⚠ Not connected to the ClaimDesk backend, so nothing can be read from or saved to the database.
      Start it with <code>./start.sh</code> (or <code>./venv/bin/uvicorn backend.main:app --port 8000</code>) and restart this app's server.`;
    document.body.prepend(bar);
  }
  const wasDown = !bar.classList.contains("hidden");
  bar.classList.toggle("hidden", ok);
  if (ok && wasDown) refresh();
}
checkBackend();
setInterval(checkBackend, 5000);
