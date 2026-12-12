/* ClaimDesk ops app — Level 3B claims reviewer copilot.
   The copilot only reads (tools on the backend). It drafts; the surveyor applies, edits or discards.
   Every LLM turn and tool call is shown live here and kept on the Copilot log page. */

const COPILOT_STATUSES = ["MANUAL_REVIEW", "SENIOR_REVIEW"];
const DECISION_UI = {
  APPROVE: { label: "Approve", icon: "✓", action: "approve" },
  REJECT: { label: "Reject", icon: "✗", action: "reject" },
  REQUEST_DOCUMENTS: { label: "Request documents", icon: "📄", action: "docs" },
  ESCALATE_SENIOR: { label: "Escalate to senior", icon: "⬆", action: "senior" },
  NEED_HUMAN_JUDGEMENT: { label: "Needs your judgement", icon: "🤔", action: "note" },
};
const TOOL_ICON = {
  get_claim: "📋", get_policy: "📑", get_policy_claims: "🗂", calculate_payout: "🧮", check_rules: "⚖️",
  get_garage: "🔧", lookup_rule: "📖", get_outbox: "✉️", submit_recommendation: "📝",
};

let cpConfig = null;     // /api/agent/config
let cpRules = null;      // clause id → text (for tooltips)
let cpRun = null;        // run shown in the claim detail
let cpPoll = null;
let cpOpenSteps = new Set();
let cpTraceOpen = null;  // null = automatic (open while running)
let copilotDraft = null; // {runId, decision, amount, message} once "Use this draft" was clicked
let cpSeen = { run: null, seq: 0, rec: false };  // what is already on screen → only new lines animate
// Short how-to, shown in the claim page (before the first run) and on the Copilot log page
const CP_GUIDE = `<details class="cp-guide"><summary>How to use the copilot</summary><ol>
  <li>Pick a car surveyor (Aayush or Vaibhav) on Home. Trisha is view-only and can't run it.</li>
  <li>Open a claim in <b>manual</b> or <b>senior review</b> (queue tabs) and press <b>✨ Review this claim</b>. You can type your own question first, e.g. “Is this a duplicate?”.</li>
  <li>Watch <b>What the copilot did</b>: every tool call appears live. Click a line to see the raw data. ⏸ lines are Groq's free-tier rate limit; it waits and carries on (about 30–60 s per review).</li>
  <li>Read the draft: decision, <b>why</b> (hover a clause chip for the rule text), <b>For you to check</b>, and the 🛡 server checks. A failed check means: don't trust that part.</li>
  <li>Edit the message to the customer if needed, then <b>Use this draft →</b>. It only fills your decision form. Check the action and amount, and press <b>Confirm</b> yourself. Or press <b>Discard</b>.</li>
  <li>Ask follow-ups in the box under the draft (“Why not fast-track?”). Every run, and whether you accepted, edited or discarded it, is on the <b>✨ Copilot log</b> page.</li>
</ol></details>`;
const cpSig = r => r ? `${r.id}|${r.status}|${(r.steps || []).length}|${r.outcome}` : "";

async function cpLoadMeta() {
  if (!cpConfig) cpConfig = await api("/agent/config").catch(() => ({ configured: false, error: true }));
  if (!cpRules) cpRules = await api("/agent/rules").then(r => r.clauses).catch(() => ({}));
}

async function loadCopilot(c) {
  stopCopilotPoll();
  cpRun = null;
  cpOpenSteps = new Set();
  cpTraceOpen = null;
  if (!copilotDraft || copilotDraft.claimId !== c.claim_id) copilotDraft = null;
  await cpLoadMeta();
  try {
    const { runs } = await api(`/agent/runs?claim_id=${encodeURIComponent(c.claim_id)}&limit=1`);
    if (runs.length) cpRun = await api(`/agent/runs/${runs[0].id}`);
  } catch { /* no runs yet */ }
  renderCopilot();
  if (cpRun && cpRun.status === "running") startCopilotPoll();
}

function stopCopilotPoll() { if (cpPoll) clearInterval(cpPoll); cpPoll = null; }

function startCopilotPoll() {
  stopCopilotPoll();
  const id = cpRun.id;
  cpPoll = setInterval(async () => {
    if (!selected || !cpRun || cpRun.id !== id) return stopCopilotPoll();
    try {
      const next = await api(`/agent/runs/${id}`);
      const changed = cpSig(next) !== cpSig(cpRun);
      cpRun = next;
      if (changed) renderCopilot();
      if (cpRun.status !== "running") {
        stopCopilotPoll();
        if (cpRun.status === "done") toast(cpRun.recommendation ? "Copilot draft ready — review it" : "Copilot answered");
        reloadSidePanels();
      }
    } catch { /* keep polling */ }
  }, 900);
}

// Refresh audit trail etc. without losing the copilot box state
async function reloadSidePanels() {
  if (!selected) return;
  const keep = { cpRun, cpOpenSteps, cpTraceOpen, copilotDraft };
  const msg = $("cp-msg") ? $("cp-msg").value : null;
  await openDetail(selected.claim_id, { keepCopilot: true });
  ({ cpRun, cpOpenSteps, cpTraceOpen, copilotDraft } = keep);
  renderCopilot();
  if (msg != null && $("cp-msg")) $("cp-msg").value = msg;
}

async function startReview() {
  const instr = ($("cp-instr") && $("cp-instr").value.trim()) || "";
  try {
    cpRun = await api("/agent/review", { claim_id: selected.claim_id, surveyor: me, instruction: instr });
    cpOpenSteps = new Set();
    cpTraceOpen = null;
    copilotDraft = null;
    renderCopilot();
    renderActions();
    startCopilotPoll();
  } catch (e) { toast(e.message); }
}

async function askCopilot() {
  const q = $("cp-ask").value.trim();
  if (!q) return;
  try {
    cpRun = await api(`/agent/runs/${cpRun.id}/ask`, { surveyor: me, question: q });
    cpTraceOpen = true;
    renderCopilot();
    startCopilotPoll();
  } catch (e) { toast(e.message); }
}

function useDraft() {
  const rec = cpRun.recommendation;
  const ui = DECISION_UI[rec.decision] || DECISION_UI.NEED_HUMAN_JUDGEMENT;
  copilotDraft = { runId: cpRun.id, claimId: selected.claim_id, decision: rec.decision,
                   amount: rec.amount_inr, message: $("cp-msg").value.trim() };
  action = ui.action;
  renderActions();
  const first = (rec.reasons || [])[0];
  const comment = ui.action === "reject"
    ? (first ? first.point : rec.summary)
    : ui.action === "note" ? `Copilot #${cpRun.id}: ${rec.summary}` : `Per copilot draft #${cpRun.id}: ${rec.summary}`;
  $("comment").value = comment.slice(0, 350);
  if ($("approve-amt") && rec.amount_inr != null) $("approve-amt").value = rec.amount_inr;
  if ($("cust-msg")) $("cust-msg").value = copilotDraft.message;
  $("actions").scrollIntoView({ behavior: "smooth", block: "center" });
  $("actions").classList.add("flash");
  setTimeout(() => $("actions") && $("actions").classList.remove("flash"), 1200);
  toast("Draft copied into your decision form — check it, then confirm");
}

async function discardDraft() {
  const note = prompt("Why are you discarding the copilot's draft? (optional, for the log)") ;
  if (note === null) return;
  try {
    cpRun = await api(`/agent/runs/${cpRun.id}/outcome`, { surveyor: me, outcome: "discarded", note });
    copilotDraft = null;
    renderActions();
    toast("Draft discarded — logged");
    reloadSidePanels();
  } catch (e) { toast(e.message); }
}

function clearDraft() { copilotDraft = null; renderActions(); }

// ---------- rendering ----------
function clauseChip(id) {
  const t = (cpRules || {})[String(id || "").toUpperCase()];
  return `<span class="clause ${t ? "" : "bad"}" title="${esc(t || "Not a clause in the rulebook")}">${esc(id || "?")}</span>`;
}

function stepRow(st) {
  const open = cpOpenSteps.has(st.seq);
  let icon = "•", title = "", body = "";
  if (st.kind === "start") { icon = "🙋"; title = `<b>Asked:</b> ${esc(st.summary)}`; }
  else if (st.kind === "human") { icon = "👤"; title = `<b>${esc(st.name)}:</b> ${esc(st.summary)}`; }
  else if (st.kind === "llm") {
    icon = "🧠"; title = `<span class="muted">model ${esc(st.summary)} · ${(st.ms / 1000).toFixed(1)}s</span>`;
    if (st.result && st.result.reasoning) body = `<pre class="cp-pre">${esc(st.result.reasoning)}</pre>`;
  } else if (st.kind === "tool") {
    icon = TOOL_ICON[st.name] || "🔧";
    const args = Object.values(st.args || {}).map(v => esc(JSON.stringify(v))).join(", ");
    title = `<code class="tool">${esc(st.name)}(${args})</code> <span class="cp-sum">${esc(st.summary)}</span>`;
    body = `<pre class="cp-pre">${esc(JSON.stringify(st.result, null, 2))}</pre>`;
  } else if (st.kind === "recommendation") { icon = "📝"; title = `<b>Submitted draft:</b> ${esc(st.summary)}`; body = `<pre class="cp-pre">${esc(JSON.stringify(st.args, null, 2))}</pre>`; }
  else if (st.kind === "guardrails") {
    const fails = (st.result || []).filter(x => !x.ok).length;
    icon = fails ? "⚠️" : "🛡"; title = `<b>Server checked the draft:</b> ${esc(st.summary)}`;
  } else if (st.kind === "answer") { icon = "💬"; title = `<div class="cp-answer">${esc(st.summary).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")}</div>`; }
  else if (st.kind === "error") { icon = "⛔"; title = `<b>Stopped:</b> ${esc(st.summary)}`; }
  else if (st.kind === "wait") { icon = "⏸"; title = `<span class="muted">${esc(st.summary)}</span>`; }
  const fresh = st.seq > cpSeen.seq ? "fresh" : "";
  const clickable = body ? `onclick="cpToggleStep(${st.seq})" class="cp-step clickable ${st.kind} ${fresh}"` : `class="cp-step ${st.kind} ${fresh}"`;
  return `<li ${clickable}><span class="cp-ico">${icon}</span><div class="cp-line">${title}${body && open ? body : ""}
    ${body ? `<span class="cp-more">${open ? "hide" : "details"}</span>` : ""}</div></li>`;
}

function cpToggleStep(seq) { cpOpenSteps.has(seq) ? cpOpenSteps.delete(seq) : cpOpenSteps.add(seq); renderCopilot(); }
function cpToggleTrace(ev) { cpTraceOpen = ev.target.open; }

function recCard(run) {
  const rec = run.recommendation;
  const ui = DECISION_UI[rec.decision] || DECISION_UI.NEED_HUMAN_JUDGEMENT;
  const g = run.guardrails || [];
  const fails = g.filter(x => !x.ok);
  const decided = DECIDED.includes(selected.status);
  const outcome = run.outcome ? `<div class="cp-outcome o-${run.outcome}">Draft <b>${run.outcome}</b> by ${esc(run.outcome_by)}${run.outcome_note ? ` · ${esc(run.outcome_note)}` : ""}</div>` : "";
  const fresh = !cpSeen.rec ? "fresh" : "";
  return `<div class="cp-rec ${fresh}">
    <div class="cp-verdict">
      <span class="cp-dec d-${rec.decision}">${ui.icon} ${ui.label}${rec.amount_inr != null ? ` · ${inr(rec.amount_inr)}` : ""}</span>
      <span class="cp-conf c-${rec.confidence}">${esc(rec.confidence)} confidence</span>
      <span class="cp-guard ${fails.length ? "warn" : ""}" title="${esc(g.map(x => (x.ok ? "✓ " : "✗ ") + x.check).join("\n"))}">🛡 ${g.length - fails.length}/${g.length} checks</span>
    </div>
    <p class="cp-summary">${esc(rec.summary)}</p>
    <h4>Why</h4>
    <ul class="cp-reasons">${(rec.reasons || []).map(r => `<li>${clauseChip(r.clause)} ${esc(r.point)} <span class="cp-ev">via ${esc(r.evidence)}</span></li>`).join("")}</ul>
    ${(rec.risks || []).length ? `<h4>Risks</h4><ul class="cp-list">${rec.risks.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
    ${(rec.open_questions || []).length ? `<h4>For you to check</h4><ul class="cp-list q">${rec.open_questions.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
    ${(rec.documents_to_request || []).length ? `<p><b>Documents to ask for:</b> ${rec.documents_to_request.map(d => `<span class="chip">${fmt(d)}</span>`).join("")}</p>` : ""}
    <details class="cp-checks" ${fails.length ? "open" : ""}><summary>Server checks on this draft ${fails.length ? `<b class="warn-t">· ${fails.length} failed — fix before using</b>` : "· all passed"}</summary>
      <ul>${g.map(x => `<li class="${x.ok ? "ok" : "no"}">${x.ok ? "✓" : "✗"} ${esc(x.check)}${x.detail ? ` <span class="muted">— ${esc(x.detail)}</span>` : ""}</li>`).join("")}</ul>
    </details>
    <h4>Draft message to ${esc(selected.pol.holder_first_name)} <span class="muted sm">(edit freely — nothing is sent until you confirm)</span></h4>
    <textarea id="cp-msg" rows="4" maxlength="1200">${esc(rec.customer_message || "")}</textarea>
    ${outcome}
    <div class="cp-btns">
      <button class="btn btn-sm" onclick="useDraft()" ${!canAct() || decided || run.outcome === "discarded" ? "disabled" : ""}>Use this draft →</button>
      <button class="btn btn-sm btn-ghost" onclick="discardDraft()" ${!canAct() || run.outcome ? "disabled" : ""}>Discard</button>
      <span class="muted sm">The copilot can't approve, reject or send anything — you do.</span>
    </div>
  </div>`;
}

function renderCopilot() {
  const box = $("copilot-box");
  if (!box || !selected) return;
  const c = selected;
  const eligible = COPILOT_STATUSES.includes(c.status);
  const run = cpRun;
  const running = run && run.status === "running";
  if (!run || cpSeen.run !== run.id) cpSeen = { run: run ? run.id : null, seq: 0, rec: false };
  const head = `<div class="cp-head"><h3>✨ Claims copilot</h3>
    <span class="muted sm">${cpConfig && cpConfig.model ? esc(cpConfig.model) + " · " : ""}reads only · you decide</span></div>`;

  if (!cpConfig || !cpConfig.configured) {
    box.innerHTML = head + `<p class="cp-off">Not switched on yet. Put the Groq API key in <code>.env</code> (<code>GROQ_API_KEY=…</code>) and restart the backend.</p>
      ${run ? "" : ""}`;
    if (!run) return;
  }

  const startForm = eligible && !running && canAct() ? `<div class="cp-start">
      <input id="cp-instr" maxlength="300" placeholder="Review ${c.claim_id} and tell me what to do." onkeydown="if(event.key==='Enter')startReview()">
      <button class="btn btn-sm" onclick="startReview()" ${cpConfig && cpConfig.configured ? "" : "disabled"}>${run ? "↻ Review again" : "✨ Review this claim"}</button>
    </div>` : "";

  if (!run) {
    box.innerHTML = head + (eligible
      ? `<p class="muted">Investigates with read-only tools (claim, policy, claim history, payout calculator, rules R1–R8), recommends a decision with clause references and drafts the customer message.</p>
         ${canAct() ? startForm : `<p class="lock-note">🔒 ${esc(me)} is view only</p>`}${CP_GUIDE}`
      : `<p class="muted">The copilot reviews claims in <b>manual</b> or <b>senior review</b>. This one is ${fmt(c.status)}.</p>`);
    return;
  }

  const traceOpen = cpTraceOpen === null ? (running || !run.recommendation) : cpTraceOpen;
  const steps = run.steps || [];
  const tools = steps.filter(s => s.kind === "tool").length;
  box.innerHTML = head + `
    <div class="cp-meta">Run #${run.id} · ${esc(run.surveyor)} · ${niceTs(run.started_at)} · ${tools} tool call${tools === 1 ? "" : "s"}${run.tokens ? ` · ${run.tokens.toLocaleString("en-IN")} tokens` : ""}
      ${running ? `<span class="cp-live"><span class="dot"></span> working</span>` : run.status === "error" ? `<span class="cp-err-t">stopped</span>` : ""}</div>
    <details class="cp-trace" ${traceOpen ? "open" : ""} ontoggle="cpToggleTrace(event)">
      <summary>What the copilot did <span class="muted sm">— every model turn and tool call, click a line for the raw data</span></summary>
      <ol class="cp-steps">${steps.map(stepRow).join("")}
        ${running ? `<li class="cp-step thinking"><span class="cp-ico">⏳</span><div class="cp-line muted">thinking…</div></li>` : ""}</ol>
    </details>
    ${run.status === "error" ? `<p class="cp-error">⛔ ${esc(run.error || "The copilot stopped.")}</p>` : ""}
    ${run.recommendation ? recCard(run) : running ? `<div class="cp-wait">Investigating ${c.claim_id}… the draft appears here.</div>` : ""}
    ${run.recommendation && !running && canAct() ? `<div class="cp-askrow">
      <input id="cp-ask" maxlength="400" placeholder="Ask a follow-up, e.g. “Why not fast-track?” or “What if the delay is explained?”" onkeydown="if(event.key==='Enter')askCopilot()">
      <button class="btn btn-sm btn-ghost" onclick="askCopilot()">Ask</button></div>` : ""}
    ${startForm}`;
  cpSeen = { run: run.id, seq: steps.length ? steps[steps.length - 1].seq : 0, rec: !!run.recommendation };
}

// ---------- decision form hook (called by renderActions in app.js) ----------
function draftBanner() {
  if (!copilotDraft || copilotDraft.claimId !== (selected && selected.claim_id)) return "";
  const ui = DECISION_UI[copilotDraft.decision] || {};
  const wantsMsg = ["approve", "reject", "docs"].includes(action);
  return `<div class="draft-banner">✨ Using copilot draft #${copilotDraft.runId} (${esc(ui.label || "")}) <button class="linkish" onclick="clearDraft()">clear</button></div>
    ${wantsMsg ? `<label class="sm">Message the customer will get (from the draft — edit freely)</label>
      <textarea id="cust-msg" rows="4" maxlength="1200">${esc(copilotDraft.message || "")}</textarea>` : ""}`;
}

// Extra fields for /status or /note when a draft is in use. Returns {error} if the message contradicts the amount.
function draftFields() {
  if (!copilotDraft || copilotDraft.claimId !== selected.claim_id) return {};
  const out = { copilot_run_id: copilotDraft.runId };
  const m = $("cust-msg");
  if (m && m.value.trim()) {
    out.customer_message = m.value.trim();
    const amt = $("approve-amt") && action === "approve" ? parseInt($("approve-amt").value, 10) : null;
    const said = [...out.customer_message.matchAll(/₹\s?([\d,]+)/g)].map(x => parseInt(x[1].replace(/,/g, ""), 10));
    if (amt && said.length && !said.includes(amt))
      out.error = `The message says ${inr(said[0])} but the approved amount is ${inr(amt)} — make them match.`;
  }
  return out;
}

// ---------- Copilot log page ----------
let cpLogOpen = null;

async function loadCopilotLog() {
  const wrap = $("cplog-wrap");
  wrap.innerHTML = `<div class="empty">Loading…</div>`;
  await cpLoadMeta();
  $("cplog-guide").innerHTML = CP_GUIDE;
  $("cplog-config").innerHTML = cpConfig.configured
    ? `Model <b>${esc(cpConfig.model)}</b> via ${esc(cpConfig.provider)} · up to ${cpConfig.max_steps} steps · tools: ${cpConfig.tools.map(t => `<code>${t}</code>`).join(" ")}`
    : `⚠ Not configured — add <code>GROQ_API_KEY</code> to <code>.env</code> and restart the backend.`;
  try {
    const { runs } = await api("/agent/runs?limit=200");
    if (!runs.length) { wrap.innerHTML = `<div class="empty">No copilot runs yet. Open a claim in manual or senior review and press “Review this claim”.</div>`; return; }
    const n = k => runs.filter(r => r.outcome === k).length;
    const withRec = runs.filter(r => r.recommendation).length;
    wrap.innerHTML = `<div class="cp-stats">
        <div><b>${runs.length}</b><span>runs</span></div>
        <div><b>${runs.reduce((s, r) => s + r.tool_calls, 0)}</b><span>tool calls</span></div>
        <div><b>${n("accepted")}</b><span>drafts accepted</span></div>
        <div><b>${n("edited")}</b><span>edited by a person</span></div>
        <div><b>${n("discarded")}</b><span>discarded</span></div>
        <div><b>${withRec - n("accepted") - n("edited") - n("discarded")}</b><span>awaiting a decision</span></div>
      </div>
      <table class="queue cplog"><thead><tr><th>Run</th><th>Claim</th><th>Asked by</th><th>Draft</th><th>Checks</th><th>Tools</th><th>Outcome</th></tr></thead>
      <tbody>${runs.map(r => {
        const rec = r.recommendation, ui = rec ? DECISION_UI[rec.decision] || {} : null;
        const g = r.guardrails || [], ok = g.filter(x => x.ok).length;
        return `<tr onclick="cpLogToggle(${r.id})"><td><b>#${r.id}</b><div class="muted sm">${niceTs(r.started_at)}</div></td>
          <td><b>${r.claim_id}</b></td><td>${esc(r.surveyor)}<div class="muted sm">${esc(r.model)}</div></td>
          <td>${rec ? `${ui.icon} ${ui.label}${rec.amount_inr != null ? ` · ${inr(rec.amount_inr)}` : ""}<div class="muted sm">${esc(rec.confidence)} confidence</div>` : r.status === "running" ? "working…" : `<span class="muted">${r.status === "error" ? "⛔ " + esc((r.error || "").slice(0, 60)) : "—"}</span>`}</td>
          <td>${g.length ? `${ok}/${g.length}` : "—"}</td><td>${r.tool_calls}</td>
          <td>${r.outcome ? `<span class="cp-outcome o-${r.outcome}">${r.outcome}</span> <span class="muted sm">${esc(r.outcome_by || "")}</span>` : "—"}</td></tr>
          <tr class="cplog-detail ${cpLogOpen === r.id ? "" : "hidden"}" id="cplog-${r.id}"><td colspan="7"></td></tr>`;
      }).join("")}</tbody></table>`;
    if (cpLogOpen) cpLogToggle(cpLogOpen, true);
  } catch (e) { wrap.innerHTML = `<div class="empty">⚠ ${esc(e.message)}</div>`; }
}

async function cpLogToggle(id, force) {
  const row = $(`cplog-${id}`);
  if (!row) return;
  if (!force && cpLogOpen === id) { row.classList.add("hidden"); cpLogOpen = null; return; }
  document.querySelectorAll(".cplog-detail").forEach(r => r.classList.add("hidden"));
  cpLogOpen = id;
  row.classList.remove("hidden");
  const run = await api(`/agent/runs/${id}`);
  row.firstElementChild.innerHTML = `<ol class="cp-steps log">${run.steps.map(st => {
    const args = st.kind === "tool" ? `(${Object.values(st.args || {}).map(v => esc(JSON.stringify(v))).join(", ")})` : "";
    return `<li class="cp-step ${st.kind}"><span class="cp-ico">${st.kind === "tool" ? TOOL_ICON[st.name] || "🔧" : { start: "🙋", llm: "🧠", recommendation: "📝", guardrails: "🛡", answer: "💬", error: "⛔", human: "👤", wait: "⏸" }[st.kind] || "•"}</span>
      <div class="cp-line"><span class="muted sm">${niceTs(st.at)}</span> ${st.kind === "tool" ? `<code class="tool">${esc(st.name)}${args}</code>` : `<b>${esc(st.kind)}</b>`} ${esc(st.summary)}</div></li>`;
  }).join("")}</ol>
  <button class="btn btn-sm btn-ghost" onclick="show('queue');openDetail('${run.claim_id}')">Open ${run.claim_id}</button>`;
}

async function showPrompt() {
  const box = $("cplog-prompt");
  if (!box.classList.contains("hidden")) { box.classList.add("hidden"); return; }
  const p = await api("/agent/prompt");
  box.innerHTML = `<h3>System prompt</h3><pre class="cp-pre big">${esc(p.system_prompt)}</pre>
    <h3>Tools the copilot can call (all read-only, except submitting its draft)</h3>
    <ul class="cp-list">${p.tools.map(t => `<li><code class="tool">${t.function.name}</code> — ${esc(t.function.description)}</li>`).join("")}</ul>`;
  box.classList.remove("hidden");
}
