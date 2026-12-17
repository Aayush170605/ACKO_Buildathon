/* ClaimDesk ops app: the claims copilot (Level 3B).
   It only reads, with tools that run on the backend. It drafts; the surveyor uses the draft, changes it or drops it.
   Everything it did is shown here, step by step, and kept in the copilot log. */

const COPILOT_STATUSES = ["MANUAL_REVIEW", "SENIOR_REVIEW"];
const DECISIONS = {
  APPROVE: { label: "Approve", action: "approve" },
  REJECT: { label: "Reject", action: "reject" },
  REQUEST_DOCUMENTS: { label: "Ask for documents", action: "docs" },
  ESCALATE_SENIOR: { label: "Send to a senior", action: "senior" },
  NEED_HUMAN_JUDGEMENT: { label: "This one needs your own judgement", action: "note" },
};
const NO_DECISION = DECISIONS.NEED_HUMAN_JUDGEMENT;
// what each tool does, in words, and its icon
const TOOLS = {
  get_claim: ["Read the claim", "file"], get_policy: ["Read the policy", "shield"], get_policy_claims: ["Looked at the other claims on this policy", "list"],
  calculate_payout: ["Worked out the payout", "sum"], check_rules: ["Went through the rules", "rules"], get_garage: ["Looked up the garage", "garage"],
  lookup_rule: ["Looked up a rule", "book"], get_outbox: ["Read the messages sent so far", "message"], submit_recommendation: ["Handed in its draft", "edit"],
};
const GUIDE = `<details class="guide"><summary>How the copilot works${icon("down")}</summary><ol>
  <li>Open a claim that is in manual or senior review, go to <b>Copilot</b> and press <b>Review this claim</b>. You can ask something specific first, such as “Is this a duplicate?”.</li>
  <li>It reads the claim, the policy and the rules. You see every step while it works. A review takes about a minute, because the free Groq plan makes it wait between steps.</li>
  <li>Read its suggestion, the reasons with the rule behind each one, and what it leaves for you to check. The server checks every draft. If a check failed, don't rely on that part.</li>
  <li><b>Use this draft</b> fills in the form on the right. Check the amount and the message, then confirm it yourself. Or drop the draft.</li>
  <li>It can't approve, reject, pay or send anything. Every run stays in the copilot log.</li>
</ol></details>`;

let cpConfig = null;      // /api/agent/config
let cpRules = {};         // clause id → its text
let cpRun = null;         // the run shown on the claim page
let cpPoll = 0;
let copilotDraft = null;  // { runId, decision, message } while a draft is in use
const cpOpen = new Set(); // what is unfolded, so the live list doesn't close it again

const agentName = r => (r.status === "running" ? "Reading" : r.status === "error" ? "Stopped" : r.recommendation ? (DECISIONS[r.recommendation.decision] || NO_DECISION).label : "No suggestion");
const amountText = rec => (rec.amount_inr != null ? `, ${inr(rec.amount_inr)}` : "");
const isRunning = () => cpRun && cpRun.status === "running";
/** What a running review waits for. The worker does the work; without one it would wait forever. */
function waitingFor(run) {
  const w = run.worker || {};
  if (w.online === false) return "Waiting: no worker is running, so nobody picks this up. Start one with: docker compose up -d worker";
  if (w.job === "queued") return "Waiting for its turn: one review at a time.";
  return "Working on it…";
}
/** A finished draft that nobody used or dropped yet. */
const draftWaiting = () => !!(cpRun && cpRun.recommendation && !cpRun.outcome && !isRunning() && selected && REVIEW.includes(selected.status));

async function cpLoadMeta() {
  if (cpConfig) return;
  [cpConfig, cpRules] = await Promise.all([
    api("/agent/config").catch(() => ({ configured: false })),
    api("/agent/rules").then(r => r.clauses).catch(() => ({})),
  ]);
}

// ---------- on the claim page ----------
async function loadCopilot(c) {
  cpRun = null;
  cpOpen.clear();
  renderCopilot();
  await cpLoadMeta();
  try {
    const { runs } = await api(`/agent/runs?claim_id=${encodeURIComponent(c.claim_id)}&limit=1`);
    const last = runs.length ? await api(`/agent/runs/${runs[0].id}`) : null;
    if (selected !== c) return;   // another claim is open by now
    cpRun = last;
  } catch { /* the log can't be read: start without it */ }
  renderCopilot();
  if (isRunning()) pollCopilot();
}

function stopCopilotPoll() { clearInterval(cpPoll); cpPoll = 0; }

function pollCopilot() {
  stopCopilotPoll();
  const id = cpRun.id, claim = selected.claim_id;
  cpPoll = setInterval(async () => {
    try {
      const run = await api(`/agent/runs/${id}`);
      if (!selected || selected.claim_id !== claim || !cpRun || cpRun.id !== id) return stopCopilotPoll();
      const changed = run.status !== cpRun.status || run.steps.length !== cpRun.steps.length;
      cpRun = run;
      if (run.status === "done") cpOpen.delete("trace");   // there is a draft or an answer to read now
      if (changed) renderCopilot();
      if (run.status === "running") return;
      stopCopilotPoll();
      if (run.status === "done") toast(run.steps[run.steps.length - 1].kind === "answer" ? "The copilot answered" : "The copilot's draft is ready", "copilot");
      reloadHistory();
    } catch { /* try again in a moment */ }
  }, 900);
}

/** The copilot writes in the claim's history too. Load it again without touching the forms. */
async function reloadHistory() {
  const c = selected;
  const fresh = await api(`/claims/${encodeURIComponent(c.claim_id)}`).catch(() => null);
  if (fresh && selected === c) { c.events = fresh.events; renderHistory(); }
}

async function startReview(ev) {
  ev.preventDefault();
  const button = ev.target.querySelector("button");
  button.disabled = true;
  try {
    const body = { claim_id: selected.claim_id, instruction: $("cp-ask").value.trim() }, action = `review:${selected.claim_id}`;
    cpRun = await api("/agent/review", body, { key: keyFor(action, body) });
    keyDone(action);
    cpOpen.clear();
    dropDraft();
    renderCopilot();
    pollCopilot();
  } catch (e) { button.disabled = false; toast(e.message, "alert"); }
}

async function askCopilot(ev) {
  ev.preventDefault();
  const question = $("cp-more").value.trim();
  if (!question) return;
  const button = ev.target.querySelector("button");
  button.disabled = true;
  try {
    cpRun = await api(`/agent/runs/${cpRun.id}/ask`, { question });
    renderCopilot();
    pollCopilot();
  } catch (e) { button.disabled = false; toast(e.message, "alert"); }
}

// ---------- using the draft ----------
function useDraft() {
  const rec = cpRun.recommendation, { action } = DECISIONS[rec.decision] || NO_DECISION;
  copilotDraft = { runId: cpRun.id, decision: rec.decision, message: (rec.customer_message || "").trim() };
  // a rejection's comment is the reason the customer reads, so it takes the first reason
  const comment = action === "reject" ? (rec.reasons || [{ point: rec.summary }])[0].point : `Copilot draft ${cpRun.id}: ${rec.summary}`;
  keep("comment", comment.slice(0, 350));
  keep("amount", rec.amount_inr ?? undefined);
  choose(action);
  renderCopilot();
  $("step").scrollIntoView({ block: "nearest", behavior: "smooth" });
  toast("The draft is in the form. Check it, then confirm.", "copilot");
}

/** Stop using the draft in the form. The draft itself stays. */
function dropDraft() {
  if (!copilotDraft) return;
  copilotDraft = null;
  delete typed[selected.claim_id];
  doing = "";
  renderStep();
  renderCopilot();
}

async function discardDraft() {
  const note = await ask({ title: "Drop this draft?", text: "It stays in the copilot log, marked as dropped.", field: "Why? (optional)", ok: "Drop it", cancel: "Keep it" });
  if (note === null) return;
  try {
    cpRun = await api(`/agent/runs/${cpRun.id}/outcome`, { outcome: "discarded", note });
    dropDraft();
    renderCopilot();
    reloadHistory();
  } catch (e) { toast(e.message, "alert"); }
}

// three small parts of the decision form in claim.js
const draftNote = () => (copilotDraft ? `<p class="using">${icon("copilot")}<span>From the copilot's draft.</span><button type="button" class="link" onclick="dropDraft()">Clear</button></p>` : "");

const TELLS_CUSTOMER = ["approve", "reject", "docs"];   // only these send a message
const draftMessage = () => (copilotDraft && TELLS_CUSTOMER.includes(doing)
  ? `<div><label for="cust-msg">Message to ${esc(holder(selected))}</label><textarea id="cust-msg" rows="5" maxlength="1200" oninput="copilotDraft.message = this.value">${esc(copilotDraft.message)}</textarea></div>` : "");

/** What a draft in use adds to the request. An error when the message names another amount than the one approved. */
function draftFields(amount) {
  if (!copilotDraft) return {};
  const out = { copilot_run_id: copilotDraft.runId }, message = $("cust-msg") ? $("cust-msg").value.trim() : "";
  if (message) {
    out.customer_message = message;
    const said = [...message.matchAll(/₹\s?([\d,]+)/g)].map(m => parseInt(m[1].replaceAll(",", ""), 10));
    if (amount && said.length && !said.includes(amount)) out.error = `The message says ${inr(said[0])}, but you approve ${inr(amount)}. Make them the same.`;
  }
  return out;
}

// ---------- what it shows ----------
/** "B2-LATE_INTIMATION" → "Late intimation". Short numbers such as M-6 and R5 stay as they are. */
const ruleName = id => (/^B2-|^[A-Z]{3,}$/.test(id) ? cap(id.replace("B2-", "").replaceAll("_", " ").toLowerCase()) : id);
/** A rule's name that unfolds its text. */
const clause = id => `<details class="clause"><summary>${esc(ruleName(String(id || "?")))}</summary><span>${esc(cpRules[String(id || "").toUpperCase()] || "There is no such rule.")}</span></details>`;

/** One thing it did, in words. The raw answer is one click away. */
function stepRow(s) {
  let name = "", iconName = "think", raw = null, quiet = false;
  if (s.kind === "tool") {
    [name, iconName] = TOOLS[s.name] || [s.name, "file"];
    if (s.name === "lookup_rule") name = `Looked up the rule ${Object.values(s.args || {}).map(ruleName).join(", ")}`;
    raw = `${s.name}(${JSON.stringify(s.args || {})})\n\n${JSON.stringify(s.result, null, 2)}`;
  } else if (s.kind === "llm") {
    name = `Thought about it for ${(s.ms / 1000).toFixed(1)} seconds`;
    raw = s.result && s.result.reasoning;
    quiet = true;
  } else if (s.kind === "wait") { [name, iconName, quiet] = ["Waited for Groq's speed limit", "pause", true]; }
  else if (s.kind === "restart") { [name, iconName, quiet] = [s.summary, "pause", true]; }
  else if (s.kind === "start") { [name, iconName] = [s.summary, "user"]; }
  else if (s.kind === "human") { [name, iconName] = [s.summary.startsWith(s.name) ? s.summary : `${s.name}: ${s.summary}`, "user"]; }
  else if (s.kind === "recommendation") { [name, iconName] = ["Handed in its draft", "edit"]; raw = JSON.stringify(s.args, null, 2); }
  else if (s.kind === "guardrails") { [name, iconName] = ["The server checked the draft", "shield"]; }
  else if (s.kind === "answer") { [name, iconName] = ["Answered", "message"]; }
  else if (s.kind === "error") { [name, iconName] = ["Stopped", "alert"]; }
  const line = `${icon(iconName)}<span>${esc(name)}${["tool", "guardrails", "error", "recommendation"].includes(s.kind) ? `<small>${esc(s.summary)}</small>` : ""}</span>`;
  return `<li class="${quiet ? "quiet" : ""}">${raw ? `<details data-seq="${s.seq}" ${cpOpen.has(s.seq) ? "open" : ""}><summary>${line}${icon("down")}</summary><pre>${esc(raw)}</pre></details>` : `<div>${line}</div>`}</li>`;
}

/** The questions asked after the draft, with their answers. */
function talk(run) {
  const out = [];
  let question = null;
  (run.steps || []).forEach(s => {
    if (s.kind === "human") question = s;
    if (s.kind === "answer") { out.push([question ? question.summary : "", s.summary]); question = null; }
  });
  if (run.status === "running" && question) out.push([question.summary, ""]);
  return out.map(([q, a]) => `<div class="talk">${q ? `<p><b>${esc(q)}</b></p>` : ""}<p>${a ? esc(a).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>") : `<span class="muted">Looking into it…</span>`}</p></div>`).join("");
}

const bullets = (title, list) => (list && list.length ? `<h3>${title}</h3><ul class="points">${list.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : "");

function draftCard(run) {
  const rec = run.recommendation, checks = run.guardrails || [], failed = checks.filter(x => !x.ok), name = esc(holder(selected));
  const usable = canAct() && !DECIDED.includes(selected.status) && !run.outcome, inForm = copilotDraft && copilotDraft.runId === run.id;
  const message = TELLS_CUSTOMER.includes((DECISIONS[rec.decision] || NO_DECISION).action) && rec.customer_message;
  return `<div class="draft">
    <p class="muted">The copilot suggests</p>
    <h2>${(DECISIONS[rec.decision] || NO_DECISION).label}${amountText(rec)}</h2>
    <p>${esc(rec.summary)}</p>
    <p class="sure">${cap(esc(rec.confidence))} confidence. ${failed.length ? `<b>${plural(failed.length, "server check")} failed, see below.</b>` : `All ${checks.length} server checks passed.`}</p>
    <h3>Why</h3><ul class="points">${(rec.reasons || []).map(r => `<li>${esc(r.point)} ${clause(r.clause)}</li>`).join("")}</ul>
    ${bullets("Check this yourself", rec.open_questions)}
    ${bullets("Risks", rec.risks)}
    ${(rec.documents_to_request || []).length ? bullets("Documents to ask for", rec.documents_to_request.map(docName)) : ""}
    ${message ? `<h3>Message to ${name}</h3><p class="letter">${esc(message)}</p>` : ""}
    ${inForm ? `<p class="using">${icon("check")}<span>This draft is in the form. Change what you want there, then confirm.</span></p>`
      : usable ? `<div class="draft-btns"><button class="btn" onclick="useDraft()">Use this draft</button><button class="btn quiet" onclick="discardDraft()">Drop it</button></div>` : ""}
    ${run.outcome ? `<p class="muted">${esc(run.outcome_by)} ${{ accepted: "used this draft as it is", edited: "used this draft with changes", discarded: "dropped this draft" }[run.outcome]}${run.outcome_note ? ` (${esc(run.outcome_note)})` : ""}.</p>` : ""}
    <details class="how" data-seq="checks" ${failed.length || cpOpen.has("checks") ? "open" : ""}><summary>What the server checked${icon("down")}</summary>
      <ul class="checks">${checks.map(x => `<li>${icon(x.ok ? "check" : "x")}<span>${x.ok ? "" : "<b>Failed:</b> "}${esc(x.check)}${x.detail ? `<small>${esc(x.detail)}</small>` : ""}</span></li>`).join("")}</ul></details></div>`;
}

function renderCopilot() {
  if (!selected) return;
  const c = selected, box = $("tab-copilot"), run = cpRun, running = isRunning(), ready = cpConfig && cpConfig.configured;
  const mayStart = ready && canAct() && !running && COPILOT_STATUSES.includes(c.status);
  renderTabs();
  const question = $("cp-more") ? $("cp-more").value : "";   // keep what was typed
  const form = label => `<form class="cp-form" onsubmit="startReview(event)"><label for="cp-ask">Anything it should look at? <span class="muted">(optional)</span></label>
    <div><input id="cp-ask" maxlength="300" placeholder="For example: is this a duplicate?"><button class="btn">${label}</button></div></form>`;

  if (!run) {
    const why = !cpConfig ? "One moment…" : !ready ? "The copilot isn't switched on. Put a GROQ_API_KEY in the .env file and run ./start.sh again."
      : !COPILOT_STATUSES.includes(c.status) ? `The copilot helps with claims in manual or senior review. This one is: ${STATUS[c.status].toLowerCase()}.`
      : !canAct() ? "A surveyor can ask the copilot to read this claim." : "";
    box.innerHTML = `<div class="cp-intro">${tile("copilot")}<h2>Let the copilot read this claim first</h2>
      <p>It reads the claim, the policy and the rules, suggests a decision and writes the message to ${esc(holder(c))}. You decide.</p>
      ${why ? `<p class="locked">${icon("info")}<span>${esc(why)}</span></p>` : `${toPrice(c) ? `<p class="locked">${icon("info")}<span>This claim has no prices yet, so it can't suggest an amount. Enter the prices first.</span></p>` : ""}${form("Review this claim")}`}
      ${GUIDE}</div>`;
    return;
  }

  const steps = run.steps || [], first = running && !run.recommendation;
  box.innerHTML = `
    ${first ? `<h2>Reading the claim…</h2>` : ""}
    ${run.status === "error" ? `<p class="locked">${icon("alert")}<span>${esc(run.error || "The copilot stopped.")}</span></p>` : ""}
    ${run.recommendation ? draftCard(run) : ""}
    ${talk(run)}
    ${run.recommendation && !running && canAct() ? `<form class="cp-form" onsubmit="askCopilot(event)"><label for="cp-more">Ask the copilot something about this claim</label>
      <div><input id="cp-more" maxlength="400" placeholder="For example: why not fast track?" value="${esc(question)}"><button class="btn quiet">Ask</button></div></form>` : ""}
    <details class="trace" data-seq="trace" ${first || run.status === "error" || cpOpen.has("trace") ? "open" : ""}><summary>What it did, step by step${icon("down")}</summary>
      <ol class="did">${steps.map(stepRow).join("")}${running ? `<li class="busy"><div>${icon("think")}<span>${esc(waitingFor(run))}</span></div></li>` : ""}</ol></details>
    ${mayStart ? `<details class="trace" data-seq="again" ${cpOpen.has("again") || run.status === "error" ? "open" : ""}><summary>Let it read the claim again${icon("down")}</summary>${form("Review again")}</details>` : ""}
    <p class="muted small">Asked by ${esc(run.surveyor)}, ${niceTs(run.started_at)}. Run ${run.id}, ${esc(run.model)}.</p>`;
  rememberOpen(box);
}

/** Keep the unfolded parts unfolded when the list is drawn again. */
function rememberOpen(box) {
  box.querySelectorAll("details[data-seq]").forEach(d => d.addEventListener("toggle", () => {
    const key = isNaN(d.dataset.seq) ? d.dataset.seq : Number(d.dataset.seq);
    if (d.open) cpOpen.add(key); else cpOpen.delete(key);
  }));
}

/** One line under the next step, so the copilot is never more than a click away. */
function renderCopilotHint() {
  const c = selected, run = cpRun;
  const text = tabNow === "copilot" || !cpConfig || !cpConfig.configured || !REVIEW.includes(c.status) ? ""
    : isRunning() ? "The copilot is reading this claim"
    : draftWaiting() ? `The copilot suggests: <b>${(DECISIONS[run.recommendation.decision] || NO_DECISION).label}${amountText(run.recommendation)}</b>`
    : !run && canAct() && COPILOT_STATUSES.includes(c.status) && !toPrice(c) ? "Let the copilot read it first" : "";
  draw($("step-copilot"), text ? `<a href="${claimLink(c.claim_id, "copilot")}">${icon("copilot")}<span>${text}</span>${icon("next")}</a>` : "");
}

// ---------- the log page ----------
async function loadCopilotLog(open = 0) {
  await cpLoadMeta();
  let runs;
  try { runs = (await api("/agent/runs?limit=200")).runs; } catch (e) { draw($("cplog"), problem(e.message)); return; }
  const n = k => runs.filter(r => r.outcome === k).length;
  if (runs.length) $("cplog-sub").textContent = `${plural(runs.length, "review")} so far. Drafts used as they were: ${n("accepted")}, with changes: ${n("edited")}, dropped: ${n("discarded")}.`;
  draw($("cplog"), !runs.length
    ? `<div class="empty">${tile("copilot")}<b>The copilot hasn't read a claim yet.</b><span>Open a claim in manual or senior review and go to its Copilot tab.</span></div>`
    : `<div class="run cols" aria-hidden="true"><span>Claim</span><span>It suggested</span><span>What happened</span><span>Asked by</span></div>
      ${runs.map(r => {
        const checks = r.guardrails || [], failed = checks.filter(x => !x.ok).length;
        return `<details class="runs" id="run-${r.id}" ontoggle="openRun(this, ${r.id})"><summary class="run">
          <span><b>${esc(r.claim_id)}</b><small>Run ${r.id}</small></span>
          <span><b>${agentName(r)}${r.recommendation ? amountText(r.recommendation) : ""}</b><small>${r.status === "error" ? esc(r.error || "") : checks.length ? (failed ? `${failed} of ${checks.length} checks failed` : `All ${checks.length} checks passed`) : ""}</small></span>
          <span>${r.outcome ? `${{ accepted: "Used as it was", edited: "Used with changes", discarded: "Dropped" }[r.outcome]}<small>${esc(r.outcome_note || `by ${r.outcome_by}`)}</small>` : `<span class="muted">Nothing yet</span>`}</span>
          <span>${esc(r.surveyor)}<small>${niceTs(r.started_at)}</small></span>${icon("down")}</summary><div class="run-in"></div></details>`;
      }).join("")}`);
  draw($("cplog-about"), `${GUIDE}<details class="guide" ontoggle="showPrompt(this)"><summary>Its instructions and tools${icon("down")}</summary><div></div></details>
    <p class="muted small">${cpConfig.configured ? `Model ${esc(cpConfig.model)} on ${cap(esc(cpConfig.provider))}, at most ${cpConfig.max_steps} steps for one review.` : "Not switched on: put a GROQ_API_KEY in the .env file and run ./start.sh again."}</p>`);
  if (open && $(`run-${open}`)) { $(`run-${open}`).open = true; $(`run-${open}`).scrollIntoView({ block: "center" }); }
}

async function openRun(el, id) {
  const box = el.querySelector(".run-in");
  if (!el.open || box.innerHTML) return;
  box.innerHTML = `<p class="muted">Loading…</p>`;
  try {
    const run = await api(`/agent/runs/${id}`);
    box.innerHTML = `${talk(run)}<ol class="did">${run.steps.map(stepRow).join("")}</ol><a class="btn quiet s" href="${claimLink(run.claim_id, "copilot")}">Open claim ${esc(run.claim_id)}</a>`;
  } catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}

async function showPrompt(el) {
  const box = el.querySelector("div");
  if (!el.open || box.innerHTML) return;
  try {
    const p = await api("/agent/prompt");
    box.innerHTML = `<p>Every tool only reads. The last one hands in the draft.</p><dl class="tools-list">${p.tools.map(t => `<div><dt>${esc(t.function.name)}</dt><dd>${esc(t.function.description)}</dd></div>`).join("")}</dl>
      <h3>Instructions</h3><pre>${esc(p.system_prompt)}</pre>`;
  } catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}
