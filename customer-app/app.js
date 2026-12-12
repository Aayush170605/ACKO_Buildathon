/* ClaimDesk customer app — vanilla JS.
   All calls go to /api on this same origin; server.js forwards them to the
   FastAPI backend, which reads and writes the shared SQLite DB.

   Filing is a wizard: one small question per screen. The customer never types
   repair prices — they upload the garage's quotation or pick a garage, and a
   surveyor prices it. The payout breakdown (with a "why?" per line) then shows
   on the tracking page, from the same backend calculation the engine uses. */
const API = "/api";

const DOCS_BY_TYPE = {
  accident: ["RC", "DRIVING_LICENCE", "REPAIR_ESTIMATE", "PHOTOS"],
  theft: ["RC", "DRIVING_LICENCE", "FIR", "BOTH_KEYS"],
  flood: ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
  glass: ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
  fire: ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
};
const DOC_INFO = {
  RC: ["Registration certificate (RC)", "The car's ownership card"],
  DRIVING_LICENCE: ["Driving licence", "Of whoever was driving"],
  REPAIR_ESTIMATE: ["Repair estimate", "The garage's quotation"],
  PHOTOS: ["Photos of the damage", "2–4 clear photos from different sides"],
  FIR: ["Police FIR", "A copy of the police complaint"],
  BOTH_KEYS: ["Both car keys", "You'll hand them over to us"],
};
const docLabel = d => (DOC_INFO[d] || [d])[0];
const TYPES = [
  { id: "accident", icon: "🚗", name: "Accident", sub: "Hit something, or something hit you" },
  { id: "theft", icon: "🔑", name: "Theft", sub: "The car was stolen" },
  { id: "flood", icon: "🌊", name: "Flood or storm", sub: "Water or natural calamity damage" },
  { id: "glass", icon: "🪟", name: "Broken glass", sub: "Windscreen, windows or mirrors" },
  { id: "fire", icon: "🔥", name: "Fire", sub: "Damage from fire" },
];
const typeName = t => (TYPES.find(x => x.id === t) || { name: t }).name;

// What the customer sees for each internal status. Internal "reject recommended"
// is shown as "being reviewed": a person always makes the final call.
const STAGES = ["Filed", "Checking", "Decision", "Repaired & paid"];
const REVIEW_NEXT = "A claims specialist is checking the details. We'll update you here within 48 hours.";
const STATUS_INFO = {
  NEW: { label: "Received", done: 1, next: "We're checking your policy, documents and estimate. This usually takes minutes." },
  DOCS_PENDING: { label: "Needs documents", done: 1, you: true, next: "As soon as the documents arrive, we finish checking your claim." },
  CUSTOMER_CONFIRMATION_PENDING: { label: "Waiting for your OK", done: 1, you: true, next: "Tell us whether to go ahead. Your claim is safe while you decide." },
  MANUAL_REVIEW: { label: "Being reviewed", done: 1, next: REVIEW_NEXT },
  SENIOR_REVIEW: { label: "With a senior reviewer", done: 1, next: "Bigger claims get a second pair of eyes. We'll update you here within 48 hours." },
  REJECT_RECOMMENDED: { label: "Being reviewed", done: 1, next: REVIEW_NEXT },
  FAST_TRACK_APPROVED: { label: "Approved", done: 3, next: "Your garage can start repairs. At a network garage there's nothing to pay except the ₹1,000 deductible." },
  APPROVED: { label: "Approved", done: 3, next: "Your garage can start repairs. We'll settle the amount shown here." },
  SETTLED: { label: "Paid", done: 4, next: "All done." },
  REJECTED: { label: "Not approved", done: 3, final: true, next: "We've written to you with the reason. Reply to that message if you'd like us to take another look." },
  AUTO_CLOSED: { label: "Closed", done: 3, final: true, next: "Closed because the documents didn't arrive in time. You can file again anytime." },
  WITHDRAWN: { label: "Withdrawn by you", done: 3, final: true, next: "You chose to handle this one yourself, so your no-claim bonus stays safe." },
};
const PRICING = { label: "Pricing your quotation", done: 1, next: "Our surveyor is checking the garage's quotation line by line. Your payout appears here as soon as it's priced — usually within a few hours." };
const awaitingPricing = c => c.claim_type !== "theft" && !(c.estimate || []).length;
const statusInfo = (s, c) => (c && s === "MANUAL_REVIEW" && awaitingPricing(c) ? PRICING
  : STATUS_INFO[s] || { label: String(s || "update").replaceAll("_", " ").toLowerCase(), done: 1, next: "" });

// ---------- state ----------
let policy = null;
let garages = [];
let demos = [];
let homeMode = "file";
const F = {                       // the claim being filed
  type: null,
  dec: { licence: true, alcohol: false, commercial: false },
  repair: null,                   // "quote" | "garage"
  quote: null,                    // { name, type, size, dataUrl }
  garageId: null,                 // picked in "I need a garage"
  docs: new Set(),
};
let stepIdx = 0;

// ---------- helpers ----------
const $ = id => document.getElementById(id);
const inr = n => "₹" + Math.round(n || 0).toLocaleString("en-IN");
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const isoDay = d => new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const todayISO = () => isoDay(new Date());
const niceDate = iso => new Date(iso + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
const niceTs = ts => ts.replace("T", " ").slice(0, 16);
const kb = n => n > 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB";

function toast(msg) {
  const t = $("toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(toast.t);
  toast.t = setTimeout(() => t.classList.add("hidden"), 2600);
}

/** fetch JSON from the backend; throws an Error with a human message on failure */
async function api(path, body) {
  let r;
  try {
    r = await fetch(API + path, body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
  } catch {
    throw new Error("Can't reach ClaimDesk right now. Check your connection and try again.");
  }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    const d = data.detail;
    throw new Error(typeof d === "string" ? d : Array.isArray(d) ? "Some details look off — please check the form." : r.status === 413 ? "That file is too big. Please keep it under 5 MB." : "Something went wrong. Please try again.");
  }
  return data;
}

// ---------- views ----------
function show(view) {
  ["home", "file", "track"].forEach(v => {
    $(`view-${v}`).classList.toggle("hidden", view !== v);
    $(`nav-${v}`).classList.toggle("active", view === v);
  });
  window.scrollTo({ top: 0 });
}

function setMode(mode) {
  homeMode = mode;
  $("tg-file").classList.toggle("on", mode === "file");
  $("tg-track").classList.toggle("on", mode === "track");
  $("home-reg-wrap").classList.toggle("hidden", mode === "track");
  $("home-go").textContent = mode === "file" ? "Start my claim" : "Show my claims";
  $("home-err").textContent = "";
}

function homeDemoPicked() {
  const d = demos.find(x => x.claim_id === $("home-demo").value);
  if (!d) return;
  $("home-policy").value = d.policy_no;
  $("home-reg").value = d.reg_no;
}

function homeGo() {
  const no = $("home-policy").value.trim();
  const reg = $("home-reg").value.trim();
  if (!no || (homeMode === "file" && !reg)) {
    $("home-err").textContent = homeMode === "file" ? "Enter your policy number and vehicle registration, or pick a sample customer." : "Enter your policy number, or pick a sample customer.";
    return;
  }
  if (homeMode === "file") {
    resetFileForm();
    $("policy-no").value = no; $("reg-no").value = reg;
    $("demo-pick").value = $("home-demo").value;
    show("file"); next();
  } else {
    $("track-policy-no").value = no;
    $("track-demo-pick").value = $("home-demo").value;
    show("track"); loadClaimsForPolicy($("home-demo").value || null);
  }
}

// ---------- demo dropdowns (synthetic claims in the DB) ----------
// The phrase after the dash comes from the live claim's status — never a made-up
// promise. If the claim isn't in the DB (e.g. after a reset), the option says so.
async function loadDemos() {
  try { demos = (await api("/demo-claims")).demo; } catch { demos = []; }
  const labels = await Promise.all(demos.map(async d => {
    if (!d.in_db) return "sample policy, no claim yet";
    try { const c = await api(`/claims/${d.claim_id}`); return statusInfo(c.status, c).label; }
    catch { return "sample policy"; }
  }));
  const opts = `<option value="">— choose a sample customer —</option>` + demos.map((d, i) =>
    `<option value="${d.claim_id}">${esc(d.holder_first_name)} · ${esc(d.make_model)} · ${d.policy_no} — ${esc(labels[i])}</option>`).join("");
  ["home-demo", "demo-pick", "track-demo-pick"].forEach(id => { $(id).innerHTML = opts; });
}

function pickDemoPolicy() {
  const d = demos.find(x => x.claim_id === $("demo-pick").value);
  if (!d) return;
  $("policy-no").value = d.policy_no;
  $("reg-no").value = d.reg_no;
  lookupPolicy();
}

function pickDemoTrack() {
  const d = demos.find(x => x.claim_id === $("track-demo-pick").value);
  if (!d) return;
  $("track-policy-no").value = d.policy_no;
  loadClaimsForPolicy(d.claim_id);
}

// =====================================================================
// Wizard
// =====================================================================
const STEP_LABELS = { policy: "Policy", type: "What happened", details: "When & how", repair: "Repair", payout: "Payout", docs: "Documents", review: "Submit" };
const stepList = () => ["policy", "type", "details", F.type === "theft" ? "payout" : "repair", "docs", "review"];
const stepEl = name => document.querySelector(`.step[data-step="${name}"]`);

function renderStep() {
  const list = stepList();
  const name = list[stepIdx];
  document.querySelectorAll(".step").forEach(el => el.classList.toggle("hidden", el.dataset.step !== name));
  $("wiz-count").textContent = `Step ${stepIdx + 1} of ${list.length}`;
  const left = list.length - stepIdx - 1;
  $("wiz-time").textContent = left ? `About ${Math.max(1, Math.round(left * 0.5))} min left` : "Last step";
  $("bar-fill").style.width = `${((stepIdx + 1) / list.length) * 100}%`;
  $("steps").innerHTML = list.map((s, i) =>
    `<li class="${i < stepIdx ? "done" : i === stepIdx ? "on" : ""}" ${i < stepIdx ? `onclick="goTo('${s}')"` : ""}>${STEP_LABELS[s]}</li>`).join("");
  if (name === "type") renderTypeTiles();
  if (name === "repair") renderRepair();
  if (name === "payout") renderTheftPayout();
  if (name === "docs") renderDocTiles();
  if (name === "review") renderReview();
  const first = stepEl(name).querySelector("input:not([type=checkbox]):not([type=file]), textarea");
  if (first && name !== "type" && !first.value) setTimeout(() => first.focus({ preventScroll: true }), 50);
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function goTo(name) {
  const i = stepList().indexOf(name);
  if (i >= 0 && i <= stepIdx + 1) { stepIdx = i; renderStep(); }
}

function back() { if (stepIdx > 0) { stepIdx--; renderStep(); } }

/** Validate the current step; move on only when it's complete. */
async function next() {
  const name = stepList()[stepIdx];
  const err = msg => { const el = $(`err-${name}`); if (el) el.textContent = msg || ""; return !msg; };
  err("");
  if (name === "policy") {
    if (!policy) { await lookupPolicy(); return; }  // first show "Hi <name>", then Continue
  } else if (name === "type") {
    if (!F.type) return err("Pick what happened to continue.");
  } else if (name === "details") {
    const d = $("incident-date").value;
    if (!d) return err("Add the date it happened.");
    if (d > todayISO()) return err("The date can't be in the future.");
    if ($("description").value.trim().length < 5) return err("Add a line about what happened — it helps our team move faster.");
  } else if (name === "repair") {
    if (!F.repair) return err("Choose one: upload a quotation, or pick a garage.");
    if (F.repair === "quote") {
      if (!F.quote) return err("Attach the garage's quotation (PDF or photo).");
      if (!$("quote-garage").value) return err("Tell us which garage gave you the quotation.");
      if ($("quote-garage").value === "OTHER" && $("other-garage").value.trim().length < 3) return err("Type the garage's name as printed on the quotation.");
      if (!$("quote-confirm").checked) return err("Please confirm the garage's name is on the quotation — our surveyor checks it.");
    } else if (!F.garageId) return err("Pick a garage from the list.");
  } else if (name === "docs") {
    const missing = requiredDocs().filter(d => !F.docs.has(d));
    if (missing.length) return err(`Still needed: ${missing.map(docLabel).join(", ")}. Tap each one you have.`);
  }
  if (stepIdx < stepList().length - 1) { stepIdx++; renderStep(); }
}

// ---------- step 1: policy lookup ----------
async function lookupPolicy() {
  const err = $("err-policy");
  err.textContent = "";
  const no = $("policy-no").value.trim();
  const reg = $("reg-no").value.trim();
  if (!no || !reg) { err.textContent = "Enter both your policy number and vehicle registration."; return; }
  const btn = $("btn-policy");
  btn.classList.add("loading"); btn.textContent = "Looking…";
  try {
    policy = await api(`/policies?policy_no=${encodeURIComponent(no)}&reg_no=${encodeURIComponent(reg)}`);
    if (!garages.length) garages = (await api("/garages")).garages;
    const active = todayISO() >= policy.start_date && todayISO() <= policy.end_date;
    $("policy-info").classList.remove("hidden");
    $("policy-info").innerHTML = `
      <div class="pc-hi">Hi ${esc(policy.holder_first_name)} 👋</div>
      <div>We found your <b>${esc(policy.vehicle.make_model)}</b> · ${esc(policy.vehicle.reg_no)}</div>
      <div class="meta">Policy ${policy.policy_no} · covered ${niceDate(policy.start_date)} – ${niceDate(policy.end_date)} · insured value ${inr(policy.idv_inr)}</div>
      <div class="chips">${policy.zero_dep_addon ? `<span class="chip">Zero-dep add-on</span>` : ""}
        ${policy.ncb_percent ? `<span class="chip">${policy.ncb_percent}% no-claim bonus</span>` : ""}
        ${active ? `<span class="chip">Cover active today</span>` : `<span class="chip strong">Cover not active today</span>`}</div>`;
    btn.textContent = "Continue →";
    $("incident-date").max = todayISO();
    return true;
  } catch (e) {
    policy = null;
    $("policy-info").classList.add("hidden");
    err.textContent = e.message;
    btn.textContent = "Find my policy";
  } finally {
    btn.classList.remove("loading");
  }
}

function policyChanged() {
  if (!policy) return;
  policy = null;
  $("policy-info").classList.add("hidden");
  $("btn-policy").textContent = "Find my policy";
}

// ---------- step 2: claim type ----------
function renderTypeTiles() {
  $("type-tiles").innerHTML = TYPES.map(t => `
    <button class="tile ${F.type === t.id ? "on" : ""}" onclick="pickType('${t.id}')">
      <span class="tile-icon">${t.icon}</span><b>${t.name}</b><span>${t.sub}</span></button>`).join("");
}

function pickType(t) {
  if (F.type !== t) { F.type = t; F.docs = new Set(); if (F.repair === "quote" && F.quote && t !== "theft") F.docs.add("REPAIR_ESTIMATE"); }
  renderTypeTiles();
  setTimeout(next, 180);  // one tap is the answer — move on
}

// ---------- step 3: details ----------
function quickDate(daysAgo) {
  const d = new Date(); d.setDate(d.getDate() - daysAgo);
  $("incident-date").value = isoDay(d);
}

document.querySelectorAll(".yn").forEach(row => {
  row.querySelectorAll("button").forEach(b => b.onclick = () => {
    row.querySelectorAll("button").forEach(x => x.classList.toggle("on", x === b));
    F.dec[row.dataset.key] = b.dataset.v === "1";
    $("dec-note").classList.toggle("hidden", F.dec.licence && !F.dec.alcohol && !F.dec.commercial);
  });
});

// ---------- step 4: repair (quotation upload or find a garage) ----------
const sortedGarages = () => {
  const city = policy ? policy.city : "";
  return garages.slice().sort((a, b) => (b.city === city) - (a.city === city) || (b.network - a.network) || a.name.localeCompare(b.name));
};

function renderRepair() {
  $("ch-quote").classList.toggle("on", F.repair === "quote");
  $("ch-garage").classList.toggle("on", F.repair === "garage");
  $("quote-panel").classList.toggle("hidden", F.repair !== "quote");
  $("garage-panel").classList.toggle("hidden", F.repair !== "garage");
  if (!$("quote-garage").options.length) {
    $("quote-garage").innerHTML = `<option value="">— choose the garage —</option>` + sortedGarages().map(g =>
      `<option value="${g.garage_id}">${esc(g.name)} · ${esc(g.city)}${g.network ? " · cashless" : ""}</option>`).join("") +
      `<option value="OTHER">Another garage (not in this list)</option>`;
    const cities = [...new Set(garages.map(g => g.city))].sort();
    $("garage-city").innerHTML = `<option value="">All cities</option>` + cities.map(c => `<option ${policy && c === policy.city ? "selected" : ""}>${esc(c)}</option>`).join("");
  }
  if (F.repair === "garage") renderGarageCards();
}

function setRepair(mode) {
  F.repair = mode;
  // the uploaded quotation is the repair estimate; a garage still to quote isn't (yet)
  if (mode === "quote" && F.quote) F.docs.add("REPAIR_ESTIMATE"); else F.docs.delete("REPAIR_ESTIMATE");
  $("err-repair").textContent = "";
  renderRepair();
}

function renderGarageCards() {
  const city = $("garage-city").value;
  const cashless = $("cashless-only").checked;
  const list = sortedGarages().filter(g => (!city || g.city === city) && (!cashless || g.network));
  $("garage-cards").innerHTML = list.length ? list.map(g => {
    const on = F.garageId === g.garage_id;
    return `<div class="gcard ${on ? "on" : ""}" onclick="pickGarage('${g.garage_id}')">
      <div class="gcard-top"><b>${esc(g.name)}</b><span class="chip ${g.network ? "strong" : ""}">${g.network ? "Cashless" : "Pay & claim back"}</span></div>
      <div class="gcard-meta">📍 ${esc(g.area || g.city)}, ${esc(g.city)}</div>
      ${g.address ? `<div class="gcard-addr">${esc(g.address)}</div>` : ""}
      ${g.hours ? `<div class="gcard-addr">🕘 ${esc(g.hours)}</div>` : ""}
      ${g.phone ? `<a class="gcard-tel" href="tel:${g.phone.replace(/\s/g, "")}" onclick="event.stopPropagation()">📞 ${esc(g.phone)}</a>` : ""}
      <div class="gcard-pick">${on ? "✓ Your garage" : "Choose this garage"}</div>
    </div>`;
  }).join("") : `<div class="empty">No garages match. Try "All cities".</div>`;
}

function pickGarage(id) {
  F.garageId = id;
  renderGarageCards();
  const g = garages.find(x => x.garage_id === id);
  toast(`${g.name} selected${g.network ? " — cashless repair" : ""}`);
}

function handleQuoteFile(file) {
  const err = $("err-repair");
  err.textContent = "";
  if (!file) return;
  const okType = ["application/pdf", "image/png", "image/jpeg", "image/webp"].includes(file.type);
  if (!okType) { err.textContent = "The quotation must be a PDF or a photo (JPG, PNG or WEBP)."; return; }
  if (file.size > 5 * 1024 * 1024) { err.textContent = "That file is over 5 MB. A phone photo or a PDF is plenty."; return; }
  const reader = new FileReader();
  reader.onload = () => {
    F.quote = { name: file.name, type: file.type, size: file.size, dataUrl: reader.result };
    if (F.type !== "theft") F.docs.add("REPAIR_ESTIMATE");
    renderQuotePreview();
  };
  reader.onerror = () => { err.textContent = "We couldn't read that file. Try another one."; };
  reader.readAsDataURL(file);
}

function renderQuotePreview() {
  const box = $("quote-preview");
  if (!F.quote) { box.classList.add("hidden"); $("drop").classList.remove("hidden"); return; }
  box.classList.remove("hidden");
  $("drop").classList.add("hidden");
  const img = F.quote.type.startsWith("image/");
  box.innerHTML = `${img ? `<img src="${F.quote.dataUrl}" alt="Quotation preview">` : `<span class="pdf-badge">PDF</span>`}
    <div class="qp-text"><b>${esc(F.quote.name)}</b><span class="muted">${kb(F.quote.size)} · attached ✓</span></div>
    <button class="btn btn-ghost btn-sm" onclick="removeQuote()">Replace</button>`;
}

function removeQuote() {
  F.quote = null;
  F.docs.delete("REPAIR_ESTIMATE");
  $("quote-file").value = "";
  renderQuotePreview();
}

$("quote-file").addEventListener("change", e => handleQuoteFile(e.target.files[0]));
["dragenter", "dragover"].forEach(ev => $("drop").addEventListener(ev, e => { e.preventDefault(); $("drop").classList.add("over"); }));
["dragleave", "drop"].forEach(ev => $("drop").addEventListener(ev, e => { e.preventDefault(); $("drop").classList.remove("over"); }));
$("drop").addEventListener("drop", e => handleQuoteFile(e.dataTransfer.files[0]));
$("quote-garage").addEventListener("change", () => $("other-garage-wrap").classList.toggle("hidden", $("quote-garage").value !== "OTHER"));
$("garage-city").addEventListener("change", renderGarageCards);
$("cashless-only").addEventListener("change", renderGarageCards);

// ---------- step 4b: theft payout ----------
async function renderTheftPayout() {
  const box = $("theft-breakdown");
  box.innerHTML = `<div class="muted">Working it out…</div>`;
  try {
    const p = await api("/payout-preview", { policy_no: policy.policy_no, claim_type: "theft", incident_date: $("incident-date").value, estimate: [] });
    box.innerHTML = `
      <div class="bline"><span>Insured value of your car (IDV)</span><span>${inr(p.idv_inr)}</span></div>
      <div class="bline ded"><span>Compulsory deductible <button class="why" onclick="toggleWhy(this)">why?</button></span><span>−${inr(p.deductible)}</span></div>
      <div class="whytext hidden">Every claim has a fixed ₹1,000 you pay yourself. It keeps premiums lower for everyone.</div>
      <div class="bline total"><span>You'll receive</span><span>${inr(p.payable_inr)}</span></div>`;
  } catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}

// ---------- step 5: documents ----------
/** Required now. With "I need a garage" the quotation can't exist yet, so it's asked for after filing. */
function requiredDocs() {
  return DOCS_BY_TYPE[F.type].filter(d => !(d === "REPAIR_ESTIMATE" && F.repair === "garage"));
}

function renderDocTiles() {
  const later = F.repair === "garage" && DOCS_BY_TYPE[F.type].includes("REPAIR_ESTIMATE");
  $("doc-tiles").innerHTML = DOCS_BY_TYPE[F.type].map(d => {
    const fromQuote = d === "REPAIR_ESTIMATE" && F.repair === "quote" && F.quote;
    if (d === "REPAIR_ESTIMATE" && later)
      return `<div class="doc-tile later"><span class="dt-box">⏳</span><div><b>${docLabel(d)}</b><span>Your garage sends this after inspecting the car. Upload it from the tracking page — we'll remind you.</span></div></div>`;
    const on = F.docs.has(d);
    return `<button class="doc-tile ${on ? "on" : ""} ${fromQuote ? "locked" : ""}" ${fromQuote ? "" : `onclick="toggleDoc('${d}')"`}>
      <span class="dt-box">${on ? "✓" : ""}</span>
      <div><b>${docLabel(d)}</b><span>${fromQuote ? `Your quotation (${esc(F.quote.name)})` : DOC_INFO[d][1]}</span></div></button>`;
  }).join("");
  const n = requiredDocs().filter(d => F.docs.has(d)).length;
  $("docs-sub").textContent = `${n} of ${requiredDocs().length} ready. Tap each one you have — getting them all in now means no back-and-forth later.`;
}

function toggleDoc(d) {
  F.docs.has(d) ? F.docs.delete(d) : F.docs.add(d);
  $("err-docs").textContent = "";
  renderDocTiles();
}

// ---------- step 6: review + payout explainer ----------
function garageForClaim() {
  if (F.type === "theft") return { id: "NONE", name: "No repair (theft)", network: false };
  if (F.repair === "quote") {
    const v = $("quote-garage").value;
    if (v === "OTHER") return { id: "OTHER", name: $("other-garage").value.trim(), network: false };
    const g = garages.find(x => x.garage_id === v);
    return { id: v, name: g ? g.name : v, network: !!(g && g.network) };
  }
  const g = garages.find(x => x.garage_id === F.garageId);
  return { id: F.garageId, name: g ? g.name : "", network: !!(g && g.network) };
}

function renderReview() {
  const g = garageForClaim();
  const decs = [F.dec.licence ? "Valid licence" : "No valid licence", F.dec.alcohol ? "Alcohol/drugs involved" : "No alcohol or drugs", F.dec.commercial ? "Commercial use" : "Private use"];
  const rows = [
    ["Car", `${esc(policy.vehicle.make_model)} · ${esc(policy.vehicle.reg_no)} · ${policy.policy_no}`, "policy"],
    ["What happened", `${typeName(F.type)} on ${niceDate($("incident-date").value)}<div class="muted">${esc($("description").value.trim())}</div>`, "type"],
    ["Quick checks", decs.join(" · "), "details"],
  ];
  if (F.type !== "theft") rows.push(["Repair", F.repair === "quote"
    ? `Quotation from <b>${esc(g.name)}</b> <span class="muted">(${esc(F.quote.name)})</span>`
    : `<b>${esc(g.name)}</b> will quote the repair`, "repair"]);
  rows.push(["Documents", DOCS_BY_TYPE[F.type].map(d => F.docs.has(d) ? `✓ ${docLabel(d)}` : `<span class="muted">⏳ ${docLabel(d)} (later)</span>`).join("<br>"), "docs"]);
  $("review-list").innerHTML = rows.map(([k, v, s]) =>
    `<div class="rv"><div class="rv-k">${k}</div><div class="rv-v">${v}</div><button class="linkish" onclick="goTo('${s}')">Change</button></div>`).join("");
  renderExplainer(g);
}

/** How the payout will be worked out — real rates for this car from the backend's own calculator. */
async function renderExplainer(g) {
  const box = $("payout-explainer");
  const stake = ncbAtStake();
  if (F.type === "theft") {
    const p = await api("/payout-preview", { policy_no: policy.policy_no, claim_type: "theft", incident_date: $("incident-date").value, estimate: [] }).catch(() => null);
    box.innerHTML = p ? `<div class="explain"><h3>You'll receive ${inr(p.payable_inr)}</h3><p class="sub">Insured value ${inr(p.idv_inr)} − ₹1,000 deductible, after a senior reviewer checks the claim.</p></div>` : "";
    return;
  }
  const parts = ["plastic", "fibreglass", "metal", "paint", "glass", "labour"];
  let p = null;
  try {
    p = await api("/payout-preview", { policy_no: policy.policy_no, claim_type: F.type, incident_date: $("incident-date").value,
      estimate: parts.map(pt => ({ item: pt, part_type: pt, amount_inr: 1000 })) });
  } catch { /* explainer is a nice-to-have */ }
  box.innerHTML = `<div class="explain">
    <h3>How your payout will be worked out</h3>
    <p class="sub">Once the quotation is priced, each part is reduced by its wear-and-tear rate below, then ₹1,000 deductible comes off. These are the real rates for your car today.</p>
    ${p ? `<div class="rates">${p.lines.map(l => `<div class="rate" title="${esc(l.why)}"><span>${l.part_type[0].toUpperCase() + l.part_type.slice(1)}</span><b>${l.dep_rate ? "−" + Math.round(l.dep_rate * 100) + "%" : "0%"}</b></div>`).join("")}</div>
      ${p.zero_dep_applied ? `<p class="sub">✓ Your zero-dep add-on applies, so nothing is taken off for wear and tear.</p>` : ""}` : ""}
    <ul class="explain-list">
      <li>${g.network ? `<b>${esc(g.name)}</b> is a network garage — repairs are <b>cashless</b>. The garage bills us directly.` : `${esc(g.name || "This garage")} isn't in our network, so you pay the garage and we pay you back.`}</li>
      ${stake > 0 ? `<li>Honest heads-up: if the payout comes to less than <b>${inr(stake)}</b> (your no-claim bonus at renewal), we'll tell you before going ahead — sometimes paying yourself is the better deal.</li>` : ""}
    </ul></div>`;
}

function ncbAtStake() { return Math.round((policy.ncb_percent * policy.base_od_premium_inr) / 100); }
function toggleWhy(btn) { btn.closest(".bline").nextElementSibling.classList.toggle("hidden"); }

// ---------- submit ----------
async function submitClaim() {
  const err = $("err-review");
  err.textContent = "";
  const btn = $("submit-btn");
  const g = garageForClaim();
  const body = {
    policy_no: policy.policy_no,
    claim_type: F.type,
    incident_date: $("incident-date").value,
    garage_id: g.id,
    description: $("description").value.trim() + (g.id === "OTHER" ? ` [Garage: ${g.name}]` : ""),
    documents_submitted: [...F.docs],
    estimate: [],                         // customers never price repairs
    quote_pending: F.type !== "theft",    // the garage's quotation is priced by a surveyor
    driver_had_valid_licence: F.dec.licence,
    alcohol_involved: F.dec.alcohol,
    commercial_use: F.dec.commercial,
    cause: F.type === "accident" ? "collision" : F.type,
  };
  if (F.type !== "theft" && F.repair === "quote" && F.quote)
    body.quotation = { filename: F.quote.name, content_type: F.quote.type, data_base64: F.quote.dataUrl, issuer: g.name };
  btn.disabled = true; btn.textContent = "Submitting…";
  try {
    const c = await api("/claims", body);
    const info = statusInfo(c.status, { claim_type: F.type, estimate: [] });
    $("wizard").classList.add("hidden");
    const done = $("file-done");
    done.classList.remove("hidden");
    const missingNow = c.missing_documents.map(docLabel);
    done.innerHTML = `
      <div class="card done">
        <div class="big-tick">✓</div>
        <h1>Claim submitted</h1>
        <div class="cid">${c.claim_id}</div>
        <p>Status: <span class="status-pill ${info.you ? "you" : ""}">${info.label}</span></p>
        ${c.status === "FAST_TRACK_APPROVED" || F.type === "theft" ? `<p>Estimated payout <b>${inr(c.estimated_payable_inr)}</b></p>` : ""}
        ${missingNow.length ? `<div class="info need"><h4>Next from you</h4>${F.repair === "garage" && c.missing_documents.includes("REPAIR_ESTIMATE")
          ? `Drop the car at <b>${esc(g.name)}</b>. When they give you the quotation, upload it from the tracking page.` : `Please send: ${missingNow.join(", ")}.`}</div>` : ""}
        <p class="sub">${info.next} Every update shows on the tracking page — no need to call us.</p>
        <div class="done-actions">
          <button class="btn" onclick="trackJustFiled('${policy.policy_no}','${c.claim_id}')">Track this claim</button>
          <button class="btn btn-ghost" onclick="resetFileForm();show('file')">File another claim</button>
        </div>
      </div>`;
    window.scrollTo({ top: 0, behavior: "smooth" });
  } catch (e) {
    err.textContent = e.message;
  } finally {
    btn.disabled = false; btn.textContent = "Submit claim";
  }
}

function trackJustFiled(policyNo, claimId) {
  $("track-policy-no").value = policyNo;
  show("track");
  loadClaimsForPolicy(claimId);
}

function resetFileForm() {
  policy = null;
  Object.assign(F, { type: null, dec: { licence: true, alcohol: false, commercial: false }, repair: null, quote: null, garageId: null, docs: new Set() });
  ["policy-no", "reg-no", "description", "incident-date", "other-garage"].forEach(id => { $(id).value = ""; });
  $("demo-pick").value = ""; $("quote-file").value = ""; $("quote-confirm").checked = false; $("quote-garage").innerHTML = "";
  $("policy-info").classList.add("hidden"); $("btn-policy").textContent = "Find my policy";
  $("other-garage-wrap").classList.add("hidden"); $("dec-note").classList.add("hidden");
  document.querySelectorAll(".yn").forEach(row => row.querySelectorAll("button").forEach(b =>
    b.classList.toggle("on", (row.dataset.key === "licence") === (b.dataset.v === "1"))));
  document.querySelectorAll("[id^=err-]").forEach(e => { e.textContent = ""; });
  renderQuotePreview();
  $("file-done").classList.add("hidden");
  $("wizard").classList.remove("hidden");
  stepIdx = 0;
  renderStep();
}

// =====================================================================
// Track
// =====================================================================
let trackPolicy = null;

async function loadClaimsForPolicy(focusClaimId = null) {
  const err = $("track-err");
  err.textContent = "";
  const no = $("track-policy-no").value.trim().toUpperCase();
  const box = $("track-results");
  if (!no) { err.textContent = "Enter your policy number, or pick a sample customer."; return; }
  box.innerHTML = `<div class="card"><div class="empty">Fetching your claims…</div></div>`;
  try {
    const [{ claims }, pol] = await Promise.all([
      api(`/claims?policy_no=${encodeURIComponent(no)}`),
      api(`/policies/${encodeURIComponent(no)}`).catch(() => null),
    ]);
    if (!garages.length) garages = (await api("/garages").catch(() => ({ garages: [] }))).garages;
    if (!pol) { box.innerHTML = ""; err.textContent = "We couldn't find that policy number. Check it and try again."; return; }
    trackPolicy = pol;
    if (!claims.length) {
      box.innerHTML = `<div class="card"><div class="empty">No claims on ${esc(pol.holder_first_name)}'s ${esc(pol.vehicle.make_model)} yet. Hope it stays that way!<br>
        <button class="btn btn-ghost" onclick="resetFileForm();show('file')">File a claim</button></div></div>`;
      return;
    }
    // claims that need the customer first, then newest
    claims.sort((a, b) => (statusInfo(b.status, b).you ? 1 : 0) - (statusInfo(a.status, a).you ? 1 : 0) || b.reported_at.localeCompare(a.reported_at));
    if (focusClaimId) claims.sort((a, b) => (b.claim_id === focusClaimId) - (a.claim_id === focusClaimId));
    box.innerHTML = claims.map(c => claimCard(c, pol)).join("");
    claims.forEach(c => fillPayout(c, pol));
    if (focusClaimId && $(`card-${focusClaimId}`)) {
      loadTimeline(focusClaimId);
      $(`card-${focusClaimId}`).scrollIntoView({ behavior: "smooth", block: "start" });
    }
  } catch (e) {
    box.innerHTML = "";
    err.textContent = e.message;
  }
}

function progressBar(info) {
  return `<div class="progress">${STAGES.map((s, i) => {
    const label = i === 2 && info.final ? info.label : s;
    const cls = i < info.done ? "done" : i === info.done ? "current" : "";
    return `<div class="stage ${cls}"><span class="dot">${i < info.done ? "✓" : i + 1}</span>${label}</div>`;
  }).join("")}</div>`;
}

function claimCard(c, pol) {
  const info = statusInfo(c.status, c);
  const missing = (DOCS_BY_TYPE[c.claim_type] || []).filter(d => !c.documents_submitted.includes(d));
  const g = garages.find(x => x.garage_id === c.garage_id);
  let need;
  if (c.status === "DOCS_PENDING" && missing.length) {
    need = `<div class="info need"><h4>We need from you</h4>
      ${missing.filter(d => d !== "REPAIR_ESTIMATE").map(d => `<label class="check"><input type="checkbox" class="send-doc" data-claim="${c.claim_id}" value="${d}"> ${docLabel(d)} <span class="muted">— ${DOC_INFO[d][1]}</span></label>`).join("")}
      ${missing.filter(d => d !== "REPAIR_ESTIMATE").length ? `<button class="btn btn-sm" onclick="sendDocs('${c.claim_id}')">I've sent these</button>` : ""}
      ${missing.includes("REPAIR_ESTIMATE") ? uploadBox(c, g) : ""}
      </div>`;
  } else if (c.status === "CUSTOMER_CONFIRMATION_PENDING") {
    const stake = Math.round((pol.ncb_percent * pol.base_od_premium_inr) / 100);
    need = `<div class="info need"><h4>Your call</h4>
      Claiming would reset your ${pol.ncb_percent}% no-claim bonus, worth about <b>${inr(stake)}</b> at renewal — more than this claim pays (<span id="pay-inline-${c.claim_id}">…</span>). Many people pay small repairs themselves.
      <div class="actions">
        <button class="btn btn-sm" onclick="customerDecision('${c.claim_id}','proceed')">Go ahead with the claim</button>
        <button class="btn btn-ghost btn-sm" onclick="customerDecision('${c.claim_id}','withdraw')">I'll pay it myself</button>
      </div></div>`;
  } else {
    need = `<div class="info"><h4>From you</h4>Nothing right now 🙌</div>`;
  }
  const payLabel = c.approved_amount_inr ? (c.status === "SETTLED" ? "Paid" : "Approved amount") : "Estimated payout";
  return `
    <div class="card claim-card" id="card-${c.claim_id}">
      <div class="cc-head">
        <div><div class="cc-id">${c.claim_id} · ${typeName(c.claim_type)}</div>
          <div class="meta">${esc(pol.vehicle.make_model)} · happened ${niceDate(c.incident_date)} · filed ${niceTs(c.reported_at)}</div></div>
        <span class="status-pill ${info.you ? "you" : ""}">${info.you ? "Action needed · " : ""}${info.label}</span>
      </div>
      ${progressBar(info)}
      <div class="info-grid">
        ${need}
        <div class="info"><h4>${payLabel}</h4>
          <div class="money" id="pay-${c.claim_id}">${c.approved_amount_inr ? inr(c.approved_amount_inr) : awaitingPricing(c) ? `<span class="muted small">Shown once the quotation is priced</span>` : "…"}</div>
          ${awaitingPricing(c) ? "" : `<button class="linkish" onclick="toggleBreakdown('${c.claim_id}')">How we got this ▾</button>`}
          <div id="bd-${c.claim_id}" class="breakdown hidden"></div>
          ${c.has_quotation ? `<div class="small muted" style="margin-top:6px">📄 Garage quotation received</div>` : ""}
          ${g && c.claim_type !== "theft" ? `<div class="small muted">${g.network ? "✓ Cashless at " : "Garage: "}${esc(g.name)}${g.phone ? ` · ${esc(g.phone)}` : ""}</div>` : ""}
        </div>
      </div>
      <div class="info next"><h4>What happens next</h4>${info.next}</div>
      <button class="linkish" onclick="loadTimeline('${c.claim_id}')">See full history ▾</button>
      <div id="tl-${c.claim_id}"></div>
    </div>`;
}

function uploadBox(c, g) {
  return `<div class="upload-later">
    <b>Repair estimate</b> — upload your garage's quotation (PDF or photo, up to 5 MB)
    <input type="file" id="up-${c.claim_id}" accept="application/pdf,image/png,image/jpeg,image/webp">
    <input id="up-issuer-${c.claim_id}" placeholder="Garage name on the quotation" value="${g ? esc(g.name) : ""}" maxlength="120">
    <button class="btn btn-sm" onclick="uploadLater('${c.claim_id}')">Upload quotation</button>
    <p class="err" id="up-err-${c.claim_id}"></p></div>`;
}

async function sendDocs(claimId) {
  const docs = [...document.querySelectorAll(`.send-doc[data-claim="${claimId}"]:checked`)].map(x => x.value);
  if (!docs.length) { $("track-err").textContent = "Tick the documents you've sent first."; return; }
  try {
    await api(`/claims/${claimId}/documents`, { documents: docs });
    toast("Thanks — documents received");
    loadClaimsForPolicy(claimId);
  } catch (e) { $("track-err").textContent = e.message; }
}

async function uploadLater(claimId) {
  const err = $(`up-err-${claimId}`);
  err.textContent = "";
  const file = $(`up-${claimId}`).files[0];
  const issuer = $(`up-issuer-${claimId}`).value.trim();
  if (!file) { err.textContent = "Choose the quotation file first."; return; }
  if (!["application/pdf", "image/png", "image/jpeg", "image/webp"].includes(file.type)) { err.textContent = "It must be a PDF or a photo (JPG, PNG or WEBP)."; return; }
  if (file.size > 5 * 1024 * 1024) { err.textContent = "That file is over 5 MB."; return; }
  if (issuer.length < 3) { err.textContent = "Type the garage's name as printed on the quotation."; return; }
  const dataUrl = await new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = rej; r.readAsDataURL(file); });
  try {
    await api(`/claims/${claimId}/quotation`, { filename: file.name, content_type: file.type, data_base64: dataUrl, issuer });
    toast("Quotation uploaded — our surveyor will price it");
    loadClaimsForPolicy(claimId);
  } catch (e) { err.textContent = e.message; }
}

const previews = {};
async function fillPayout(c, pol) {
  if (awaitingPricing(c)) return;
  try {
    const p = await api("/payout-preview", { policy_no: pol.policy_no, claim_type: c.claim_type, incident_date: c.incident_date, estimate: c.estimate });
    previews[c.claim_id] = p;
    const el = $(`pay-${c.claim_id}`);
    if (el && !c.approved_amount_inr) el.textContent = inr(p.payable_inr);
    const inline = $(`pay-inline-${c.claim_id}`);
    if (inline) inline.textContent = inr(p.payable_inr);
  } catch { /* leave the placeholder */ }
}

function toggleBreakdown(claimId) {
  const box = $(`bd-${claimId}`);
  const p = previews[claimId];
  if (!p) return;
  if (!box.innerHTML) {
    box.innerHTML = (p.lines.length ? p.lines.map(l => `
      <div class="bline"><span>${esc(l.item)} <span class="muted">(${l.part_type}) ${inr(l.amount_inr)} ${l.dep_rate ? `−${Math.round(l.dep_rate * 100)}%` : ""}</span>
        <button class="why" onclick="toggleWhy(this)">why?</button></span><span>${inr(l.payable_inr)}</span></div>
      <div class="whytext hidden">${esc(l.why)}</div>`).join("")
      : `<div class="bline"><span>Insured value (IDV)</span><span>${inr(p.idv_inr)}</span></div>`) +
      `<div class="bline ded"><span>Compulsory deductible <button class="why" onclick="toggleWhy(this)">why?</button></span><span>−${inr(p.deductible)}</span></div>
       <div class="whytext hidden">Every claim has a fixed ₹1,000 you pay yourself. It keeps premiums lower for everyone.</div>
       ${p.capped ? `<div class="bline ded"><span>Capped at your car's insured value</span><span>${inr(p.idv_inr)}</span></div>` : ""}
       <div class="bline total"><span>Payout</span><span>${inr(p.payable_inr)}</span></div>`;
  }
  box.classList.toggle("hidden");
}

async function customerDecision(claimId, decision) {
  try {
    await api(`/claims/${claimId}/customer-decision`, { decision });
    toast(decision === "proceed" ? "Got it — we'll go ahead" : "Claim withdrawn — your no-claim bonus is safe");
    loadClaimsForPolicy(claimId);
  } catch (e) { $("track-err").textContent = e.message; }
}

function who(actor) {
  if (actor === "customer") return "You";
  if (actor === "engine") return "Automatic check";
  if (actor === "sla") return "Reminder";
  if (actor.startsWith("ops:")) return `${actor.slice(4)} from our claims team`;
  return "ClaimDesk";
}

function friendlyNote(e) {
  let n = e.note || "";
  if (n === "seeded state") return "";
  if (/Claim Verified/.test(n)) n = n.includes(" | ") ? n.split(" | ").slice(1).join(" | ") : "";
  if (e.actor === "engine") n = n.replace(/^(Re-checked after [^:]+: )?R\d: /, "$1").replace(/ → .*$/, "");
  return n.replace(/\b[A-Z][A-Z_]{1,}[A-Z]\b/g, code => DOC_INFO[code] ? docLabel(code) : code);
}

async function loadTimeline(claimId) {
  const box = $(`tl-${claimId}`);
  if (box.dataset.open === "1") { box.innerHTML = ""; box.dataset.open = ""; return; }
  try {
    const c = await api(`/claims/${claimId}`);
    box.dataset.open = "1";
    // SLA_BREACH is an internal alert to the ops lead, not something the customer needs to see
    const events = c.events.filter(e => e.action !== "SLA_BREACH");
    if (!events.length) { box.innerHTML = `<div class="empty">No updates yet.</div>`; return; }
    box.innerHTML = `<ul class="timeline">` + events.slice().reverse().map(e => {
      const what = e.action === "CREATED" ? "You filed the claim"
        : e.action === "REMINDER_SENT" ? "We sent you a reminder"
        : e.action === "NOTE" || !e.to_status ? `${who(e.actor)} added an update`
        : `${who(e.actor)} · ${statusInfo(e.to_status).label}`;
      const note = friendlyNote(e);
      return `<li><div class="t-at">${niceTs(e.at)}</div>
        <div class="t-what">${esc(what)}</div>${note ? `<div class="t-note">${esc(note)}</div>` : ""}</li>`;
    }).join("") + `</ul>`;
  } catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}

// ---------- wire up ----------
["policy-no", "reg-no"].forEach(id => {
  $(id).addEventListener("keydown", e => { if (e.key === "Enter") next(); });
  $(id).addEventListener("input", policyChanged);
});
$("description").addEventListener("input", () => { $("desc-count").textContent = `${$("description").value.length} / 500`; });
$("track-policy-no").addEventListener("keydown", e => { if (e.key === "Enter") loadClaimsForPolicy(); });
["home-policy", "home-reg"].forEach(id => $(id).addEventListener("keydown", e => { if (e.key === "Enter") homeGo(); }));
$("nav-file").addEventListener("click", () => { if (!$("file-done").classList.contains("hidden")) resetFileForm(); });

renderStep();
loadDemos();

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
  if (ok && wasDown) loadDemos();
}
checkBackend();
setInterval(checkBackend, 5000);
