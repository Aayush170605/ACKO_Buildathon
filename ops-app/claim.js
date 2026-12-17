/* ClaimDesk ops app: the page of one claim.
   Left: what happened, the payout, the documents and the policy (or the copilot, or the history).
   Right: the next step for this claim, and only the form that step needs.
   Pricing a quotation gets the whole page: the garage's file on the left, its lines on the right. */

// what a person can do: the status it leads to, and the decision the API asks for (1 = pay, 0 = don't pay)
const ACTIONS = {
  approve: { label: "Approve", status: "APPROVED", decision: 1 },
  reject: { label: "Reject", status: "REJECTED", decision: 0 },
  docs: { label: "Ask for documents", status: "DOCS_PENDING" },
  senior: { label: "Send to a senior", status: "SENIOR_REVIEW" },
  manual: { label: "Take it back into review", status: "MANUAL_REVIEW" },
  settle: { label: "Mark as paid", status: "SETTLED", decision: 1 },
  note: { label: "Add a note" },
};
const PARTS = ["plastic", "rubber", "fibreglass", "glass", "paint", "metal", "labour"];

let selected = null;   // the open claim, with its policy, garage, messages and payout
let tabNow = "";       // "" (the claim), copilot or history
let doing = "";        // the action whose form is open on the right
const typed = {};      // claim id → what was typed there and not sent yet, so nothing is lost when you look at something else
let garages = null;
let opening = 0;       // counts openings, so a slow answer for the previous claim is ignored

const holder = c => c.pol.holder_first_name;
const payoutOf = c => c.approved_amount_inr ?? (c.preview ? c.preview.payable_inr : null);
const bonusWorth = pol => Math.round((pol.ncb_percent * pol.base_od_premium_inr) / 100);
const canPrice = c => canAct() && c.claim_type !== "theft" && !DECIDED.includes(c.status);

// ---------- open and close ----------
async function showClaim(id, tab) {
  if (!selected || selected.claim_id !== id) {
    closeClaim();
    const turn = opening;
    $("claim-head").hidden = false;
    draw($("claim-head"), `<p class="lead">Opening ${esc(id)}…</p>`);
    $("work").hidden = $("price").hidden = true;
    try {
      const c = await loadClaim(id);
      if (turn !== opening) return;
      selected = c;
      fitList(id);
    } catch (e) {
      if (turn !== opening) return;
      draw($("claim-head"), e.message !== "claim not found" ? problem(e.message)
        : `<div class="empty">${tile("search")}<b>There is no claim ${esc(id)}.</b><a class="btn quiet s" href="#claims/all">See all claims</a></div>`);
      return;
    }
    renderClaim();
    loadCopilot(selected);
  }
  showTab(tab);
}

function closeClaim() {
  opening++;
  previewTurn++;
  selected = null;
  doing = "";
  copilotDraft = null;
  stopCopilotPoll();
  Object.values(quoteUrls).forEach(URL.revokeObjectURL);
  quoteUrls = {};
  clearPricing();
}

async function loadClaim(id) {
  const c = await api(`/claims/${encodeURIComponent(id)}`);
  if (!claims.length) await refresh();   // opened by its address: the list names possible duplicates and the next claim
  const [pol, list, messages, preview] = await Promise.all([
    api(`/policies/${encodeURIComponent(c.policy_no)}`),
    garages || api("/garages").then(r => (garages = r.garages)),
    api(`/notifications?claim_id=${encodeURIComponent(id)}`).then(r => r.notifications),
    awaitingPricing(c) ? null : api("/payout-preview", { policy_no: c.policy_no, claim_id: c.claim_id, claim_type: c.claim_type, incident_date: c.incident_date, estimate: c.estimate }),
  ]);
  for (const a of c.attachments) a.src = await quoteUrl(a).catch(() => "");
  return { ...c, pol, garage: list.find(g => g.garage_id === c.garage_id), messages, preview };
}

/** After a change: the same claim again, without closing what is open. */
async function reloadClaim() {
  const id = selected.claim_id, turn = opening, c = await loadClaim(id);
  if (turn !== opening) return;
  selected = c;
  renderClaim();
  renderCopilot();
  showTab(tabNow);
}

// A quotation needs the login too, and <img>, <iframe> and links can't send one: fetch the file, show it from memory.
let quoteUrls = {};
async function quoteUrl(attachment) {
  if (!quoteUrls[attachment.id]) {
    const r = await call(attachment.url.replace(/^\/api/, ""));
    if (!r.ok) throw new Error("The quotation file couldn't be loaded.");
    quoteUrls[attachment.id] = URL.createObjectURL(await r.blob());
  }
  return quoteUrls[attachment.id];
}

function renderClaim() {
  renderClaimHead();
  renderFacts();
  renderHistory();
  renderStep();
}

/** Opened from elsewhere (the history, a bookmark): go back to a list that has this claim. */
function fitList(id) {
  if (listed().some(c => c.claim_id === id)) return;
  const row = claims.find(c => c.claim_id === id);
  view = Object.keys(VIEWS).find(v => row && VIEWS[v].has(row)) || "all";
  resetFilters();
  renderNav();
}

/** The claim's place in the list it was opened from, and the one that follows. */
function neighbours(id) {
  const list = listed(), i = list.findIndex(c => c.claim_id === id);
  if (i >= 0) place = i;
  return { i, n: list.length, next: i >= 0 ? list[i + 1] : list[Math.min(place, list.length - 1)] };
}

function renderClaimHead() {
  if (!selected) return;
  const c = selected, { i, n, next } = neighbours(c.claim_id);
  draw($("claim-head"), `<div class="crumb">
      <a class="back" href="#claims/${view}${rank ? `/${rank}` : ""}">${icon("left")}${VIEWS[view].name}</a>
      <span>${i >= 0 ? `<span class="muted small">${i + 1} of ${n}</span>` : ""}${next ? `<a class="btn quiet s" href="${claimLink(next.claim_id)}">Next claim${icon("right")}</a>` : ""}</span></div>
    <div class="title"><h1>${esc(holder(c))}'s ${esc(c.pol.vehicle.make_model)}</h1>${plate(c.pol.vehicle.reg_no)}<span class="chip">${STATUS[c.status]}</span></div>
    <p class="lead">${typeName(c.claim_type)} on ${niceDate(c.incident_date)}, reported ${niceTs(c.reported_at)}. Claim ${esc(c.claim_id)}, policy ${esc(c.policy_no)}.</p>`);
}

function showTab(tab) {
  const c = selected, pricing = tab === "price" && canPrice(c);
  $("claim-head").hidden = $("work").hidden = pricing;
  $("price").hidden = !pricing;
  if (pricing) {
    if ($("price").dataset.claim !== c.claim_id) renderPricing();
    return window.scrollTo({ top: 0 });
  }
  clearPricing();
  tabNow = ["copilot", "history"].includes(tab) ? tab : "";
  ["facts", "copilot", "history"].forEach(t => { $(`tab-${t}`).hidden = t !== (tabNow || "facts"); });
  renderTabs();
}

function renderTabs() {
  const tab = (id, name, dot = "") => `<a href="${claimLink(selected.claim_id, id)}" ${tabNow === id ? 'aria-current="page"' : ""}>${name}${dot}</a>`;
  renderCopilotHint();
  draw($("claim-tabs"), tab("", "Claim") + tab("copilot", "Copilot", draftWaiting() ? `<span class="dot"></span><span class="sr">has a draft</span>` : "") + tab("history", "History"));
}

// ---------- left: the claim ----------
/** "CL-0115 on the same policy…" with a link to that claim. */
const linkClaims = text => esc(text).replace(/\b[A-Z]+-\d+\b/g, id => (claims.some(c => c.claim_id === id) ? `<a href="${claimLink(id)}">${id}</a>` : id));

function renderFacts() {
  const c = selected, p = c.pol, d = c.declarations, why = reasons(c, p), bonus = bonusWorth(p);
  const said = [
    [d.driver_had_valid_licence !== false, "Valid driving licence", "No valid driving licence"],
    [!d.alcohol_involved, "No alcohol or drugs", "Alcohol or drugs involved"],
    [!d.commercial_use, "Private use", "Used for business"],
  ];
  const title = REVIEW.includes(c.status) ? "Why it's in review" : c.status === "FAST_TRACK_APPROVED" ? "Why it was approved" : "What stood out";
  const g = c.garage;
  const who = c.customer;   // the account the policy belongs to
  const facts = [
    ["Customer", who ? `${esc(who.name)}<small>${esc(who.email)}${who.phone ? `<br>${esc(who.phone)}` : ""}<br>Customer ID ${esc(who.customer_id)}</small>` : "No account linked"],
    ["Insured value (IDV)", inr(p.idv_inr)],
    ["Cover", `${niceDate(p.start_date)} to ${niceDate(p.end_date)}`],
    ["Zero-dep add-on", p.zero_dep_addon ? "Yes" : "No"],
    ["No-claim bonus", p.ncb_percent ? `${p.ncb_percent}%, worth ${inr(bonus)}` : "None"],
    ["First registered", niceDate(p.vehicle.first_registration_date)],
    ["Garage", g ? `${esc(g.name)}, ${esc(g.city)}<small>${g.network ? "In our network, cashless" : "Not in our network: the customer pays, we refund"}${g.phone ? `<br>${esc(g.phone)}` : ""}</small>`
      : c.claim_type === "theft" ? "None, the car was stolen" : `Not in our list${c.attachments[0] ? `<small>${esc(c.attachments[0].issuer)}</small>` : ""}`],
  ];
  $("tab-facts").innerHTML = `
    ${why.length ? `<section class="look"><h2>${title}</h2><ul>${why.map(w => `<li>${icon(c.status === "FAST_TRACK_APPROVED" ? "check" : "alert")}<span>${linkClaims(w)}</span></li>`).join("")}</ul>
      ${c.engine_reason ? `<details><summary>The rule behind it${icon("down")}</summary><p>${esc(c.engine_reason)}</p></details>` : ""}</section>` : ""}
    <section><h2>What happened</h2>
      <p class="told">${esc(c.description || "The customer didn't describe it.")}</p>
      <ul class="said">${said.map(([ok, yes, no]) => `<li class="${ok ? "" : "no"}">${icon(ok ? "check" : "alert")}${ok ? yes : no}</li>`).join("")}</ul></section>
    <section>${payoutPart(c)}</section>
    <section><h2>Documents</h2>
      <ul class="docs">${(DOCS_BY_TYPE[c.claim_type] || []).map(doc => {
        const sent = c.documents_submitted.includes(doc);
        return `<li class="${sent ? "" : "no"}"><span class="tile">${icon(DOCS[doc].icon)}</span><span><b>${docName(doc)}</b><small>${sent ? "Sent" : "Missing"}</small></span></li>`;
      }).join("")}</ul>
      ${c.attachments.map(a => `<a class="file" ${a.src ? `href="${a.src}" target="_blank"` : ""}>${tile("receipt")}<span><b>${esc(a.filename)}</b>
        <small>${a.src ? `Quotation from ${esc(a.issuer)}, ${Math.max(1, Math.round(a.size_bytes / 1024))} KB` : "This file couldn't be loaded. Open the claim again."}</small></span>${a.src ? icon("open") : ""}</a>`).join("")}</section>
    <section><h2>Car and policy</h2><dl class="facts">${facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("")}</dl></section>`;
}

function payoutPart(c) {
  const p = c.preview, link = claimLink(c.claim_id, "price");
  if (!p) {
    return `<h2>Payout</h2><p class="muted">The garage's quotation has no prices yet, so the payout isn't known.</p>${canPrice(c) ? `<a class="btn quiet s" href="${link}">${icon("edit")}Enter the prices</a>` : ""}`;
  }
  const rows = c.claim_type === "theft"
    ? `<tr><td colspan="3">Insured value</td><td>${inr(p.idv_inr)}</td></tr>`
    : p.lines.map(l => `<tr><td><b>${esc(l.item)}</b>${l.item.toLowerCase() === l.part_type ? "" : `<small>${cap(l.part_type)}</small>`}</td><td>${inr(l.amount_inr)}</td><td>${l.dep_rate ? `${Math.round(l.dep_rate * 100)}% off` : "–"}</td><td>${inr(l.payable_inr)}</td></tr>`).join("");
  const decidedOther = c.approved_amount_inr != null && c.approved_amount_inr !== p.payable_inr;
  return `<div class="h-row"><h2>Payout</h2>${canPrice(c) ? `<a class="btn quiet s" href="${link}">${icon("edit")}Change the prices</a>` : ""}</div>
    <table class="money"><thead><tr><th>Item</th><th>Garage's price</th><th>Wear</th><th>We pay</th></tr></thead><tbody>${rows}</tbody>
      <tfoot><tr><td colspan="3">The customer's share</td><td>−${inr(p.deductible)}</td></tr>
      ${p.capped ? `<tr><td colspan="3">Never more than the insured value</td><td>${inr(p.idv_inr)}</td></tr>` : ""}
      <tr class="total"><td colspan="3">${c.status === "REJECT_RECOMMENDED" ? "If you approve it anyway" : "Payout"}</td><td>${inr(p.payable_inr)}</td></tr>
      ${decidedOther ? `<tr class="total"><td colspan="3">Approved by a person</td><td>${inr(c.approved_amount_inr)}</td></tr>` : ""}</tfoot></table>
    ${p.lines.length ? `<details class="how"><summary>How each line is worked out${icon("down")}</summary><dl>${p.lines.map(l => `<div><dt>${esc(l.item)}</dt><dd>${esc(l.why)}</dd></div>`).join("")}</dl></details>` : ""}`;
}

// ---------- left: the history, with the messages that went out ----------
/** Whether the email went out. The worker sends it; the address is a made-up one for the demo. */
function mailState(m) {
  return { sent: `emailed to ${m.to_address}`, failed: `not emailed yet, trying again (${plural(m.attempts, "try", "tries")})`,
    dead: "the email could not be sent", pending: "email waiting to go out" }[m.delivery_status] || "";
}
function renderHistory() {
  const c = selected, name = holder(c);
  const done = c.events.map((e, i) => {
    const [who, did, note] = inWords(e, name);
    return { at: e.at, n: i, icon: e.actor.startsWith("ops:") || e.actor === "customer" ? "user" : e.actor === "copilot" ? "copilot" : e.actor === "sla" ? "clock" : "rules", title: `<b>${esc(who)}</b> ${esc(did)}`, note };
  });
  const sent = c.messages.map((m, i) => ({ at: m.created_at, n: 1000 - i, icon: "message",
    title: (m.to_role === "customer" ? `Message to <b>${esc(name)}</b>` : "Message to the <b>ops lead</b>") + ` <small class="mail">${esc(mailState(m))}</small>`, note: m.message }));
  $("tab-history").innerHTML = `<ol class="history">${[...done, ...sent].sort((a, b) => b.at.localeCompare(a.at) || b.n - a.n).map(x => `<li>
    <span class="tile">${icon(x.icon)}</span><div><p>${x.title}</p>${x.note ? `<p class="said-note">${linkClaims(x.note)}</p>` : ""}<time>${niceTs(x.at)}</time></div></li>`).join("")}</ol>`;
}

// ---------- right: the next step ----------
/** What this claim needs now: the one or two main buttons, and the rest under "Something else". */
function nextStep(c) {
  const name = esc(holder(c)), pay = inr(payoutOf(c)), missing = missingDocs(c).map(d => DOCS[d].short);
  const cashless = c.claim_type !== "theft" && c.garage && c.garage.network, payee = cashless ? esc(c.garage.name) : name;
  if (toPrice(c)) {
    return { title: "Price the quotation", main: ["price"], more: ["reject", "docs", "senior"],
      text: c.attachments.length ? "Copy the lines from the garage's quotation. The payout is worked out while you type." : "No quotation is uploaded. Use the estimate the garage sent you." };
  }
  switch (c.status) {
    case "REJECT_RECOMMENDED": return { title: "Confirm the rejection", text: `The rules advise not to pay. ${name} hears nothing until you decide.`,
      main: c.preview ? ["reject", "approve"] : ["reject"], more: [...(c.preview ? [] : ["price"]), "docs", "senior", "manual"] };
    case "SENIOR_REVIEW": return { title: "Senior decision", text: `Approving pays ${payee} ${pay}.`, main: ["approve", "reject"], more: ["docs", "manual"] };
    case "NEW": case "MANUAL_REVIEW": return { title: "Your decision", text: `Approving pays ${payee} ${pay}.`, main: ["approve", "reject"], more: ["docs", "senior"] };
    case "DOCS_PENDING": return { title: `Waiting for ${name}`, main: [], more: ["manual", "reject"],
      text: `${missing.length ? `Missing: ${andList(missing)}.` : "We asked for more details."} ${c.reminders_sent ? `${plural(c.reminders_sent, "reminder")} sent so far.` : "A reminder goes out after 3 days."} Without an answer the claim closes by itself after ${CLOSE_AFTER_DAYS} days.` };
    case "CUSTOMER_CONFIRMATION_PENDING": return { title: `Waiting for ${name}'s answer`, main: [], more: ["manual", "reject"],
      text: `The claim pays ${pay}, but ${name} would lose a bonus worth ${inr(bonusWorth(c.pol))}. We asked if it's worth it.` };
    case "FAST_TRACK_APPROVED": case "APPROVED": return { title: `Approved for ${pay}`, text: `Mark it as paid once ${cashless ? "the garage's bill is settled" : `the money has gone to ${name}`}.`, main: ["settle"], more: ["manual"] };
    case "SETTLED": return { title: `Paid ${pay}`, text: `On ${niceDate(c.status_updated_at)}. There is nothing left to do.`, main: [], more: ["manual"] };
    case "REJECTED": {
      const last = c.events.filter(e => e.to_status === "REJECTED").pop(), reason = last ? inWords(last, holder(c))[2] : "";
      return { title: "Rejected", text: `On ${niceDate(c.status_updated_at)}.${reason ? ` Reason: ${esc(reason)}` : ""}`, main: [], more: ["manual"] };
    }
    case "AUTO_CLOSED": return { title: "Closed", text: "The documents never came, so the claim closed by itself.", main: [], more: ["manual"] };
    default: return { title: "Withdrawn", text: `${name} keeps the no-claim bonus and pays for the repair.`, main: [], more: ["manual"] };
  }
}

function renderStep() {
  const c = selected, el = $("step"), s = nextStep(c);
  const clock = REVIEW.includes(c.status) || WAITING.includes(c.status) ? `<p class="step-due">${icon("clock")}${due(c)}</p>` : "";
  if (!canAct()) {
    el.innerHTML = `${clock}<h2>${s.title}</h2><p>${s.text}</p><p class="locked">${icon("lock")}<span>You can look at everything. Surveyors and the ops lead decide.</span></p>`;
    return;
  }
  if (doing) return renderForm();
  const label = a => (a === "approve" ? (c.status === "REJECT_RECOMMENDED" ? "Approve it anyway" : `Approve ${inr(payoutOf(c))}`) : a === "reject" ? "Reject the claim" : ACTIONS[a].label);
  const button = (a, cls) => (a === "price" ? `<a class="${cls}" href="${claimLink(c.claim_id, "price")}">Enter the prices</a>` : `<button class="${cls}" onclick="choose('${a}')">${label(a)}</button>`);
  const { next } = neighbours(c.claim_id);
  el.innerHTML = `${clock}<h2>${s.title}</h2><p>${s.text}</p>
    <div class="step-btns">${s.main.map((a, i) => button(a, `btn wide ${i ? "quiet" : ""}`)).join("")}
      ${!REVIEW.includes(c.status) && next ? `<a class="btn wide quiet" href="${claimLink(next.claim_id)}">Next claim${icon("right")}</a>` : ""}</div>
    <details class="else"><summary>Something else${icon("down")}</summary><div>${[...s.more, "note"].map(a => button(a, "")).join("")}</div></details>`;
}

function choose(action) {
  // a claim can't be moved to where it already is (a copilot draft may suggest that)
  doing = action && ACTIONS[action].status === selected.status ? "note" : action;
  renderStep();
  const first = doing && $("step").querySelector("textarea, input");
  if (first) first.focus(); else $("step").querySelector("h2").scrollIntoView({ block: "nearest" });
}

const keep = (field, value) => { (typed[selected.claim_id] ??= {})[field] = value; };

function renderForm() {
  const c = selected, name = esc(holder(c)), missing = missingDocs(c).map(d => DOCS[d].short), was = typed[c.claim_id] || {};
  const text = {
    approve: `${name} gets a message with the amount.`,
    reject: `${name} reads the reason you write here.`,
    docs: missing.length ? `${name} gets a message that asks for: ${andList(missing)}.` : `Every document is there, so write what you need. ${name} reads it.`,
    senior: "A senior decides. It stays in the queue under “High stakes”.",
    manual: "It goes back into the queue for a decision.",
    settle: "This ends the claim. Do it once the garage's bill is settled.",
    note: "Only the team sees it, in the history.",
  }[doing];
  const label = doing === "reject" ? "Reason" : doing === "note" ? "Note" : doing === "docs" && !missing.length ? "What do you need?" : `Comment for the file <span class="muted">(optional)</span>`;
  $("step").innerHTML = `<form onsubmit="submitStep(event)" novalidate>
    <button type="button" class="back" onclick="choose('')">${icon("left")}Back</button>
    <h2>${doing === "approve" ? "Approve the claim" : doing === "reject" ? "Reject the claim" : ACTIONS[doing].label}</h2><p>${text}</p>
    ${draftNote()}
    ${doing === "approve" ? `<div><label for="amount">Amount in ₹</label>
      <input id="amount" type="number" inputmode="numeric" min="0" value="${esc(was.amount ?? payoutOf(c) ?? "")}" oninput="keep('amount', this.value); amountChanged()"><p class="hint" id="amount-hint"></p></div>` : ""}
    ${draftMessage()}
    <div><label for="comment">${label}</label><textarea id="comment" rows="3" maxlength="350" oninput="keep('comment', this.value)">${esc(was.comment || "")}</textarea></div>
    <p class="err" id="step-err" role="alert"></p>
    <button class="btn wide" id="step-btn">${{ approve: "Approve", reject: "Reject the claim", docs: "Send the request", note: "Save the note" }[doing] || ACTIONS[doing].label}</button></form>`;
  if (doing === "approve") amountChanged();
}

/** Say how the typed amount compares with the rules, and put it on the button. */
function amountChanged() {
  const amount = parseInt($("amount").value, 10), engine = selected.preview ? selected.preview.payable_inr : null;
  $("step-btn").textContent = amount >= 0 ? `Approve ${inr(amount)}` : "Approve";
  $("amount-hint").textContent = engine == null ? "" : !(amount >= 0) || amount === engine ? `The rules work out ${inr(engine)}.`
    : `${inr(Math.abs(amount - engine))} ${amount > engine ? "more" : "less"} than the ${inr(engine)} the rules work out.`;
}

async function submitStep(ev) {
  ev.preventDefault();
  const c = selected, a = ACTIONS[doing], comment = $("comment").value.trim(), amount = doing === "approve" ? parseInt($("amount").value, 10) : null;
  const { error, ...fromDraft } = draftFields(amount);   // a copilot draft in use: its run and the edited message
  const stop = error || (doing === "reject" && !comment && `Write the reason. ${holder(c)} reads it.`)
    || (doing === "note" && !comment && "Write the note first.")
    || (doing === "docs" && !missingDocs(c).length && !comment && !fromDraft.customer_message && "Write what you need.")
    || (doing === "approve" && !(amount >= 0) && "Enter the amount we pay.");
  $("step-err").textContent = stop || "";
  if (stop) return;
  $("step-btn").disabled = true;
  const url = `/claims/${encodeURIComponent(c.claim_id)}`, action = `${doing}:${c.claim_id}`;
  const body = doing === "note" ? { comment, ...fromDraft }
    : { status: a.status, comment, ...(a.decision === undefined ? {} : { decision: a.decision }), ...(amount == null ? {} : { approved_amount_inr: amount }), ...fromDraft };
  try {
    // a note is no change to the claim, so it needs no version
    if (doing === "note") await api(`${url}/note`, body);
    else await api(`${url}/status`, body, { key: keyFor(action, body), version: c.version });
    keyDone(action);
    toast(doing === "note" ? "Note saved" : `${c.claim_id}: ${STATUS[a.status].toLowerCase()}`);
    delete typed[c.claim_id];
    doing = "";
    copilotDraft = null;
    await refresh();      // first the queue, so "Next claim" is right
    await reloadClaim();
    if (fromDraft.copilot_run_id) loadCopilot(selected);   // it now says who used the draft
  } catch (e) {
    if ($("step-err")) { showError($("step-err"), e); $("step-btn").disabled = false; }
  }
}

// ---------- pricing the garage's quotation ----------
const emptyLine = { item: "", part_type: "plastic", amount_inr: "" };
function clearPricing() { $("price").innerHTML = $("price").dataset.claim = ""; }

function renderPricing() {
  const c = selected, was = typed[c.claim_id] || {}, lines = was.lines || (c.estimate.length ? c.estimate : [emptyLine]);
  $("price").dataset.claim = c.claim_id;
  $("price").innerHTML = `<a class="back" href="${claimLink(c.claim_id)}">${icon("left")}Back to the claim</a>
    <h1>Price the quotation</h1>
    <p class="lead">${esc(holder(c))}'s ${esc(c.pol.vehicle.make_model)}, claim ${esc(c.claim_id)}. Enter the garage's full prices. What comes off for wear is worked out for you.</p>
    <div class="price-cols">
      <div class="quote">${c.attachments.map(a => `<figure>${a.content_type.startsWith("image/") ? `<img src="${a.src}" alt="The garage's quotation">` : `<iframe src="${a.src}" title="The garage's quotation"></iframe>`}
        <figcaption><span><b>${esc(a.issuer)}</b><small>${esc(a.filename)}</small></span><a class="btn quiet s" href="${a.src}" target="_blank">${icon("open")}Full size</a></figcaption></figure>`).join("")
        || `<div class="empty">${tile("receipt")}<b>No quotation uploaded</b><span>Use the estimate the garage sent you.</span></div>`}</div>
      <form onsubmit="savePrices(event)" novalidate>
        <div class="line cols" aria-hidden="true"><span>Item</span><span>Kind of part</span><span>Price in ₹</span><span>We pay</span></div>
        <div id="lines">${lines.map(lineRow).join("")}</div>
        <button type="button" class="btn quiet s" onclick="addLine()">${icon("plus")}Add a line</button>
        <div id="totals"></div>
        <div><label for="price-note">Comment for the file <span class="muted">(optional)</span></label><textarea id="price-note" rows="2" maxlength="350" oninput="keep('priceNote', this.value)">${esc(was.priceNote || "")}</textarea></div>
        <p class="err" id="price-err" role="alert"></p>
        <button class="btn" id="price-btn">Save the prices</button>
      </form>
    </div>`;
  $("lines").addEventListener("input", previewSoon);
  $("lines").addEventListener("keydown", e => {   // Enter goes to the next line, and adds one at the end
    if (e.key !== "Enter") return;
    e.preventDefault();
    const row = e.target.closest(".line").nextElementSibling;
    if (row) row.querySelector("input").focus(); else addLine();
  });
  previewPrices();
}

const lineRow = l => `<div class="line">
  <input class="l-item" aria-label="Item" placeholder="For example: rear bumper" value="${esc(l.item)}">
  <select class="l-part" aria-label="Kind of part">${PARTS.map(p => `<option value="${p}" ${p === l.part_type ? "selected" : ""}>${cap(p)}</option>`).join("")}</select>
  <input class="l-price" aria-label="Price in rupees" type="number" inputmode="numeric" min="0" placeholder="0" value="${esc(l.amount_inr)}">
  <span class="l-pays num">–</span>
  <button type="button" class="icon-btn" aria-label="Remove this line" onclick="removeLine(this)">${icon("x")}</button></div>`;

function addLine() {
  $("lines").insertAdjacentHTML("beforeend", lineRow(emptyLine));
  $("lines").lastElementChild.querySelector("input").focus();
}

function removeLine(button) {
  button.closest(".line").remove();
  if (!$("lines").children.length) addLine();
  previewPrices();
}

/** Every line as typed. Only the ones with a price count. */
const readLines = () => [...$("lines").children].map(row => ({
  row, item: row.querySelector(".l-item").value.trim(), part_type: row.querySelector(".l-part").value, amount_inr: parseInt(row.querySelector(".l-price").value, 10) || "",
}));
const pricedLines = lines => lines.filter(l => l.amount_inr > 0).map(({ item, part_type, amount_inr }) => ({ item: item || "Repair item", part_type, amount_inr }));

let previewTimer = 0, previewTurn = 0;
function previewSoon() { clearTimeout(previewTimer); previewTimer = setTimeout(previewPrices, 250); }

async function previewPrices() {
  if (!selected || !$("lines")) return;
  const c = selected, lines = readLines(), priced = pricedLines(lines), turn = ++previewTurn;
  keep("lines", lines.map(({ row, ...l }) => l));
  lines.forEach(l => { if (!(l.amount_inr > 0)) l.row.querySelector(".l-pays").textContent = "–"; });
  if (!priced.length) { $("totals").innerHTML = `<p class="muted">Enter a price and the payout shows up here.</p>`; return; }
  try {
    const p = await api("/payout-preview", { policy_no: c.policy_no, claim_id: c.claim_id, claim_type: c.claim_type, incident_date: c.incident_date, estimate: priced });
    if (turn !== previewTurn || !$("totals")) return;
    lines.filter(l => l.amount_inr > 0).forEach((l, i) => { l.row.querySelector(".l-pays").textContent = inr(p.lines[i].payable_inr); });
    $("totals").innerHTML = `<dl class="totals"><div><dt>The customer's share</dt><dd>−${inr(p.deductible)}</dd></div><div class="total"><dt>Payout</dt><dd>${inr(p.payable_inr)}</dd></div></dl>
      <p class="after">${icon("info")}<span>${esc(whatFollows(p))}</span></p>`;
  } catch (e) { if (turn === previewTurn && $("totals")) $("totals").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}

/** What saving does. The engine (backend/rules.py) decides; this only says it beforehand. */
function whatFollows(p) {
  const c = selected, bonus = bonusWorth(c.pol);
  if (c.estimate.length || !["NEW", "MANUAL_REVIEW", "DOCS_PENDING"].includes(c.status)) return "The claim stays where it is, with the new payout.";
  if (missingDocs(c).length) return "We still wait for the missing documents after this.";
  if (p.gross_inr > 0.75 * p.idv_inr) return "The repair costs more than 75% of the car's value, so a senior decides.";
  if (p.payable_inr > 100000) return "That's more than ₹1,00,000, so a senior decides.";
  if (RISK_FLAGS.some(f => c.flags.includes(f))) return "The rules flagged this claim, so a person decides after this.";
  if (bonus > 0 && p.payable_inr < bonus) return `${holder(c)} would lose a bonus worth ${inr(bonus)}, so we first ask if the claim is worth it.`;
  if (p.payable_inr > 25000) return "That's more than ₹25,000, so a person decides after this.";
  return c.garage && c.garage.network ? "Up to ₹25,000 at a network garage: saving approves the claim." : "The garage isn't in our network, so a person decides after this.";
}

async function savePrices(ev) {
  ev.preventDefault();
  const c = selected, estimate = pricedLines(readLines());
  $("price-err").textContent = estimate.length ? "" : "Enter at least one line with a price.";
  if (!estimate.length) return;
  $("price-btn").disabled = true;
  try {
    const body = { estimate, comment: $("price-note").value.trim() }, action = `price:${c.claim_id}`;
    const now = await api(`/claims/${encodeURIComponent(c.claim_id)}/estimate`, body, { key: keyFor(action, body), version: c.version });
    keyDone(action);
    toast(now.status === c.status ? "Prices saved" : `Prices saved. ${c.claim_id}: ${STATUS[now.status].toLowerCase()}`);
    delete typed[c.claim_id];
    await refresh();
    await reloadClaim();
    location.hash = claimLink(c.claim_id);
  } catch (e) {
    if ($("price-err")) { showError($("price-err"), e); $("price-btn").disabled = false; }
  }
}
