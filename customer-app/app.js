/* ClaimDesk customer app, plain JavaScript. Icons, messages and the backend banner come from shared/ui.js.
   All calls go to /api on this same origin; nginx (or server.js, without Docker)
   forwards them to the FastAPI backend, which reads and writes the shared database.

   A customer has an account (email and password) and one or more cars in it. Signing up
   asks for the first car's insurance straight away, so every account has a car. From then
   on the customer picks a car to file or follow a claim, and never types a policy number.
   The login token lives in this tab only (sessionStorage) and ends after 30 minutes.

   Filing is one small question per page. The customer never types repair prices:
   they upload the garage's quotation or pick a garage, and a surveyor prices it.
   The payout, with a reason on every line, then shows on the car's page. It comes
   from the same calculation the engine uses. */
const API = "/api";

// What the customer sees for each internal status. Internal "reject recommended"
// is shown as "being reviewed": a person always makes the final call.
const STAGES = ["Filed", "Checking", "Decision", "Repaired and paid"];
const IN_REVIEW = { label: "Being reviewed", done: 1, title: "A claims specialist is checking your claim", next: "They go through the details and the documents. Our target is to update you here within 48 hours." };
const START_REPAIR = "Your garage can start the repair. At a network garage we pay them directly, and you pay only the difference. Anywhere else, you pay the bill and we pay our part back to you.";
const STATUS_INFO = {
  NEW: { label: "Received", done: 1, title: "We have your claim", next: "We're checking your policy and documents. This usually takes minutes." },
  DOCS_PENDING: { label: "Needs documents", done: 1, you: true, title: "We need something from you", next: "As soon as it arrives, we finish checking your claim." },
  CUSTOMER_CONFIRMATION_PENDING: { label: "Waiting for your answer", done: 1, you: true, title: "Is this claim worth it for you?", next: "Take your time. Nothing happens to your claim while you decide." },
  MANUAL_REVIEW: IN_REVIEW,
  REJECT_RECOMMENDED: IN_REVIEW,
  SENIOR_REVIEW: { label: "With a senior reviewer", done: 1, title: "A senior reviewer is checking your claim", next: "Bigger claims get a second pair of eyes. Our target is to update you here within 48 hours." },
  FAST_TRACK_APPROVED: { label: "Approved", done: 3, title: "Your claim is approved", next: START_REPAIR },
  APPROVED: { label: "Approved", done: 3, title: "Your claim is approved", next: START_REPAIR },
  SETTLED: { label: "Paid", done: 4, title: "This claim is paid", next: "There is nothing left to do." },
  REJECTED: { label: "Not approved", done: 3, final: true, title: "We couldn't approve this claim", next: "The reason is in our message to you. Reply to it if you'd like us to take another look." },
  AUTO_CLOSED: { label: "Closed", done: 3, final: true, title: "This claim is closed", next: "We closed it because the documents didn't arrive in time. You can file again at any time." },
  WITHDRAWN: { label: "Withdrawn", done: 3, final: true, title: "You withdrew this claim", next: "You chose to pay for this one yourself, so your no-claim bonus is safe." },
};
const PRICING = { label: "Being priced", done: 1, title: "Our surveyor is pricing the repair", next: "They go through the garage's quotation line by line. What we pay appears here as soon as they are done." };
const statusInfo = (s, c) => (c && s === "MANUAL_REVIEW" && awaitingPricing(c) ? PRICING
  : STATUS_INFO[s] || { label: cap(String(s || "update").replaceAll("_", " ").toLowerCase()), done: 1, title: "", next: "" });
const YOUR_SHARE = "Every claim has a fixed ₹1,000 that you pay yourself. It helps keep premiums lower for everyone.";
const SESSION_OVER = "To keep your details safe we ended your session after 30 minutes. Log in again. Nothing you entered is lost.";
const FILE_TYPES = ["application/pdf", "image/png", "image/jpeg", "image/webp"];
const TOKEN_KEY = "claimdesk_customer_token";
const EMAIL = /^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$/;
const REG = /^(?:[A-Z]{2}\d{1,2}[A-Z]{0,3}\d{4}|\d{2}BH\d{4}[A-Z]{1,2})$/;   // the same as backend/accounts.py
const NCB = [0, 20, 25, 35, 45, 50];

// ---------- state ----------
let token = sessionStorage.getItem(TOKEN_KEY);
let me = null;                    // { customer, policies }: the account and its cars
let policy = null;                // the car a claim is being filed for
let garages = [];
let samples = null;               // sample customers, only while developing
let at = "type";                  // the form page you are on
let checked = false;              // you have seen the last page, so "Continue" goes back to it after a change
let sent = null;                  // the claim number, once it is filed
let notice = "";                  // a message for the next form page that opens
let resume = "";                  // the page to return to after logging in
let pendingType = null;           // a claim type picked on the start page before the car was chosen
let focusClaim = null;            // the claim to open first on a car's page
let carsNote = "";                // a message for the next time "Your cars" opens
let justAdded = null;             // the policy just added, highlighted once
let suNotice = "";                // a message for the signup form
const zeroDep = { su: false, ac: false };
const F = {};                     // the claim being filed
const emptyClaim = () => ({
  type: null,
  dec: { licence: true, alcohol: false, commercial: false },
  repair: null,                   // "quote" | "garage"
  quote: null,                    // { name, type, size, dataUrl }
  garageId: null,                 // picked in "I need a garage"
  docs: new Set(),
});

// ---------- helpers ----------
const isoDay = d => new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const todayISO = () => isoDay(new Date());
const fileSize = n => (n > 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB");
const ncbAtStake = pol => Math.round((pol.ncb_percent * pol.base_od_premium_inr) / 100);
const readFile = file => new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = () => no(new Error("We couldn't read that file. Try another one.")); r.readAsDataURL(file); });
const fileProblem = f => (!FILE_TYPES.includes(f.type) ? "The quotation must be a PDF or a photo (JPG, PNG or WEBP)."
  : f.size > 5 * 1024 * 1024 ? "That file is over 5 MB. A phone photo or a PDF is plenty." : "");
const digits = v => String(v || "").replace(/\D/g, "");
const amount = v => +digits(v) || 0;
const firstName = () => (me ? me.customer.name.split(" ")[0] : "");
const myPolicy = no => (me ? me.policies.find(p => p.policy_no === String(no || "").toUpperCase()) : null);
/** One year of cover: 17 Dec 2026 → 16 Dec 2027, as the backend works it out. */
function endOf(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  const end = m === 2 && d === 29 ? new Date(y + 1, 1, 28) : new Date(y + 1, m - 1, d - 1);
  return isoDay(end);
}

/** fetch JSON from the backend; throws an Error with a human message on failure.
    key: an Idempotency-Key (keyFor), so sending the same thing again files it once. */
async function api(path, body, key) {
  const headers = {}, sentToken = token;
  if (sentToken) headers.Authorization = `Bearer ${sentToken}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (key) headers["Idempotency-Key"] = key;
  let r;
  try {
    r = await fetch(API + path, body === undefined ? { headers } : { method: "POST", headers, body: JSON.stringify(body) });
  } catch {
    throw new Error("We can't reach ClaimDesk right now. Check your connection and try again.");
  }
  const data = await r.json().catch(() => ({}));
  if (r.status === 401 && sentToken) { sessionEnded(); throw new Error(SESSION_OVER); }
  if (!r.ok) {
    const d = data.detail;
    throw new Error(typeof d === "string" ? d : Array.isArray(d) ? "Some details look off. Please check the form." : r.status === 413 ? "That file is too big. Please keep it under 5 MB." : "Something went wrong. Please try again.");
  }
  return data;
}

function setToken(t) {
  token = t;
  if (t) sessionStorage.setItem(TOKEN_KEY, t); else sessionStorage.removeItem(TOKEN_KEY);
}

/** The account and its cars, with how many claims each car has. Read again whenever a list is shown. */
async function loadMe() {
  me = await api("/my/policies");
  renderNav();
  return me;
}

/** The 30 minutes are over. Everything typed stays; after logging in again you are back where you were. */
function sessionEnded() {
  if (!token) return;
  setToken(null);
  me = null;
  resume = location.hash.slice(1);
  renderNav();
  loginNote(SESSION_OVER);
  location.hash = "login";
}

function logOut() {
  setToken(null);
  me = null; resume = ""; pendingType = null; garages = [];
  resetFileForm();
  if (location.hash.length > 1) location.hash = ""; else route();
  toast("You're logged out");
}

// ---------- pages ----------
// The address holds the page (#cars, #car/MP-1003, #file/MP-1003/details), so the browser's Back button works.
const VIEWS = ["home", "login", "signup", "cars", "car", "file", "add-car"];
const NEEDS_LOGIN = ["cars", "car", "file", "add-car"];
async function route() {
  const [view, a, b] = location.hash.slice(1).split("/");
  if (view === "track") return location.replace(token ? "#cars" : "#login");     // the old address
  const page = VIEWS.includes(view) ? view : "home";
  if (NEEDS_LOGIN.includes(page) && !token) { resume = location.hash.slice(1); return location.replace("#login"); }
  if ((page === "login" || page === "signup") && token) return location.replace("#cars");
  VIEWS.forEach(v => $(`view-${v}`).classList.toggle("hidden", v !== page));
  renderNav(page);
  window.scrollTo(0, 0);
  if (page === "login") return renderLogin();
  if (page === "signup") return renderSignup(a === "car" ? 2 : 1);
  if (page === "add-car") return renderAddCar();
  if (page === "home") return;
  try { await loadMe(); } catch { return; }   // a 401 has already sent them to log in
  if (page === "cars") renderCars();
  else if (page === "car") renderCarPage(a);
  else if (page === "file") openFile(a, b);
}
window.addEventListener("hashchange", route);

function renderNav(page = location.hash.slice(1).split("/")[0] || "home") {
  $("logo").href = token ? "#cars" : "#";
  const here = p => (p === page || (p === "cars" && ["car", "file", "add-car"].includes(page)) ? ' aria-current="page"' : "");
  $("nav").innerHTML = token
    ? `<a href="#cars" aria-label="Your cars"${here("cars")}>${icon("car")}<span>Your cars</span></a><button type="button" class="nav-btn" aria-label="Log out" onclick="logOut()">${icon("logout")}<span>Log out</span></button>`
    : `<a href="#login"${here("login")}>Log in</a><a class="btn s" href="#signup">Sign up</a>`;
  $("home-start").innerHTML = token
    ? `<div class="start-row"><a class="btn" href="#cars">Go to your cars${icon("right")}</a></div><p class="hint">File a claim, or see where one is, from the car's page.</p>`
    : `<div class="start-row"><a class="btn" href="#signup">Create an account${icon("right")}</a><a class="btn quiet" href="#login">Log in</a></div>
       <p class="hint">One account for all your cars. Add each car's insurance once, then file or follow a claim in two taps.</p>
       ${samples ? `<p class="sample"><a class="link" href="#login">Just looking? Log in as one of our sample customers</a></p>` : ""}`;
}

/** Point at the field that needs fixing. */
function fieldError(errId, fieldId, message) {
  $(errId).textContent = message;
  const f = fieldId && $(fieldId);
  if (!f) return;
  f.setAttribute("aria-invalid", "true");
  (f.matches("input, select, textarea") ? f : f.querySelector("button") || f).focus();
  f.addEventListener(f.matches("input, select, textarea") ? "input" : "click", () => f.removeAttribute("aria-invalid"), { once: true });
}

document.querySelectorAll("[data-show]").forEach(b => b.addEventListener("click", () => {
  const f = $(b.dataset.show), show = f.type === "password";
  f.type = show ? "text" : "password";
  b.textContent = show ? "Hide" : "Show";
  b.setAttribute("aria-pressed", show);
}));

// =====================================================================
// Logging in
// =====================================================================
function loginNote(text) {
  $("login-note").classList.toggle("hidden", !text);
  $("login-note-text").textContent = text || "";
}

function renderLogin() {
  $("login-err").textContent = "";
  renderSamples();
  if (matchMedia("(pointer: fine)").matches) $(!$("login-email").value ? "login-email" : "login-pass").focus({ preventScroll: true });
}

async function logIn(email, password) {
  const btn = $("login-go");
  btn.disabled = true; btn.textContent = "Logging in…";
  try {
    setToken((await api("/auth/customer", { email, password })).access_token);
    await loadMe();
    $("login-pass").value = "";
    loginNote("");
    const to = resume || "cars";
    resume = "";
    toast(`Welcome back, ${firstName()}`);
    location.hash = to;
  } catch (e) {
    setToken(null);
    $("login-err").textContent = e.message;
  } finally { btn.disabled = false; btn.textContent = "Log in"; }
}

$("login-form").addEventListener("submit", e => {
  e.preventDefault();
  $("login-err").textContent = "";
  const email = $("login-email").value.trim(), password = $("login-pass").value;
  if (!EMAIL.test(email)) return fieldError("login-err", "login-email", "Enter the email you signed up with, for example imran@gmail.com.");
  if (!password) return fieldError("login-err", "login-pass", "Enter your password.");
  logIn(email, password);
});

// ---------- sample customers ----------
// Only while developing: the API answers 404 anywhere else and the list stays hidden.
async function loadSamples() {
  try { samples = await api("/demo-customers"); } catch { samples = null; }
  renderNav();
  if (!$("view-login").classList.contains("hidden")) renderSamples();
}

function renderSamples() {
  const list = samples ? samples.customers : [];
  $("samples").classList.toggle("hidden", !list.length);
  if (!list.length) return;
  $("samples-hint").textContent = `Made-up customers for trying things out. Tap one to log in as them. Their password is ${samples.password}.`;
  $("sample-list").innerHTML = list.map(c => `
    <button type="button" class="row-btn" onclick="sampleLogIn('${esc(c.email)}')">${tile("user")}
      <span><b>${esc(c.name)}</b><small>${esc(c.cars.join(", "))}</small><small>${c.needs_you ? "A claim needs them" : c.claims ? plural(c.claims, "claim") : "No claims yet"}</small></span>${icon("next")}</button>`).join("");
}

function sampleLogIn(email) {
  $("login-email").value = email;
  $("login-pass").value = samples.password;
  logIn(email, samples.password);
}

// =====================================================================
// Signing up: the account, then its first car
// =====================================================================
function renderSignup(step) {
  if (step === 2 && accountProblem()) return location.replace("#signup");
  $("su-account").classList.toggle("hidden", step !== 1);
  $("su-car").classList.toggle("hidden", step !== 2);
  $("su-back").classList.toggle("hidden", step === 1);
  $("su-alt").classList.toggle("hidden", step !== 1);
  $("su-go").innerHTML = step === 1 ? `Continue${icon("right")}` : "Create my account";
  $("su-go").dataset.step = step;
  [...$("su-steps").children].forEach((li, i) => {
    li.className = i + 1 === step ? "on" : i + 1 < step ? "done" : "";
    li.querySelector(".mark").innerHTML = i + 1 < step ? icon("check") : i + 1;
    if (i + 1 === step) li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current");
  });
  if (!$("su-car-fields").innerHTML) { $("su-car-fields").innerHTML = carFields("su"); carFieldsReady("su"); }
  $("su-err").textContent = suNotice;
  suNotice = "";
  const h = document.querySelector(step === 1 ? "#su-account h1" : "#su-car h1");
  h.focus({ preventScroll: true });
}

/** What is wrong with the account details, as [field, words]. Null when they are fine. */
function accountProblem() {
  const phone = digits($("su-phone").value);
  if ($("su-name").value.trim().length < 2) return ["su-name", "Add your full name, for example Imran Khan."];
  if (!EMAIL.test($("su-email").value.trim())) return ["su-email", "That email doesn't look right. It looks like imran@gmail.com."];
  if (!$("su-pass").value) return ["su-pass", "Choose a password."];
  if (phone && !/^(?:91|0)?[6-9]\d{9}$/.test(phone)) return ["su-phone", "A mobile number has 10 digits and starts with 6, 7, 8 or 9, for example 98765 43210. You can also leave it empty."];
  return null;
}

$("su-back").addEventListener("click", () => history.back());
$("su-form").addEventListener("submit", async e => {
  e.preventDefault();
  $("su-err").textContent = "";
  if ($("su-go").dataset.step === "1") {
    const bad = accountProblem();
    return bad ? fieldError("su-err", ...bad) : (location.hash = "signup/car");
  }
  const car = readCar("su"), bad = carProblem("su", car);
  if (bad) return fieldError("su-err", ...bad);
  const btn = $("su-go");
  btn.disabled = true; btn.textContent = "Creating your account…";
  try {
    const r = await api("/auth/signup", { name: $("su-name").value, email: $("su-email").value.trim(), password: $("su-pass").value, phone: $("su-phone").value.trim() || null, car });
    setToken(r.access_token);
    await loadMe();
    $("su-form").reset();
    $("su-car-fields").innerHTML = "";
    justAdded = r.policy_no;
    carsNote = `Your account is ready. Your ${car.make_model} is insured with us as policy ${r.policy_no}. Open it to file a claim whenever you need to.`;
    location.hash = "cars";
  } catch (err) {
    if (/already an account|email/i.test(err.message)) { suNotice = err.message; location.hash = "signup"; setTimeout(() => $("su-email").setAttribute("aria-invalid", "true")); }
    else fieldError("su-err", fieldFor(err.message, "su"), err.message);
  } finally { btn.disabled = false; btn.textContent = "Create my account"; }
});

// ---------- a car and its insurance: the same fields when signing up and in Add Vehicle Insurance ----------
function carFields(p) {
  const today = todayISO();
  return `<div class="fields">
    <div><label for="${p}-make">Make and model</label><input id="${p}-make" placeholder="Maruti Swift" maxlength="60" autocomplete="off" /><p class="hint">As on the RC, for example Hyundai Creta.</p></div>
    <div><label for="${p}-reg">Registration number</label><input id="${p}-reg" placeholder="MH-12-AB-1234" maxlength="20" autocapitalize="characters" autocomplete="off" spellcheck="false" /><p class="hint">As on the number plate: state, district, series, number.</p></div>
    <div><label for="${p}-first">First registered on</label><input id="${p}-first" type="date" max="${today}" /><p class="hint">On the RC, as the date of registration.</p></div>
    <div><label for="${p}-city">City</label><input id="${p}-city" placeholder="Pune" maxlength="40" autocomplete="address-level2" /><p class="hint">Where the car is usually kept. We show garages there first.</p></div>
    <div><label for="${p}-start">Policy starts on</label><input id="${p}-start" type="date" value="${today}" /><p class="hint" id="${p}-start-hint"></p></div>
    <div><label for="${p}-idv">Insured value (IDV)</label><div class="rupee"><span>₹</span><input id="${p}-idv" inputmode="numeric" placeholder="5,20,000" maxlength="12" /></div><p class="hint">On your policy schedule, for example ₹5,20,000.</p></div>
    <div><label for="${p}-od">Own-damage premium</label><div class="rupee"><span>₹</span><input id="${p}-od" inputmode="numeric" placeholder="9,000" maxlength="9" /></div><p class="hint">The own-damage part of the premium, for example ₹9,000.</p></div>
    <div><label for="${p}-ncb">No-claim bonus</label><select id="${p}-ncb">${NCB.map(n => `<option value="${n}">${n ? `${n}%` : "0%, none yet"}</option>`).join("")}</select><p class="hint">On your policy schedule. A new car starts at 0%.</p></div>
    <div class="full yn-field"><span class="label" id="${p}-zd-label">Zero-dep add-on</span>
      <div class="seg" role="group" aria-labelledby="${p}-zd-label" id="${p}-zd"><button type="button" data-v="1">Yes</button><button type="button" data-v="0" aria-pressed="true">No</button></div>
      <p class="hint">With it, nothing comes off for wear on parts. It is sold for cars up to 5 years old.</p></div>
  </div>
  <p class="note">${icon("info")}<span>We make the policy number when you save, in the same style as MP-1013, and show it on your car.</span></p>`;
}

/** Wire up the fields carFields() drew: the end date, the rupee amounts and the zero-dep choice. */
function carFieldsReady(p) {
  zeroDep[p] = false;
  const end = () => { const s = $(`${p}-start`).value; $(`${p}-start-hint`).textContent = s ? `Covered for one year: ${niceDate(s)} to ${niceDate(endOf(s))}.` : "Cover runs for one year."; };
  $(`${p}-start`).addEventListener("input", end);
  end();
  [`${p}-idv`, `${p}-od`].forEach(id => $(id).addEventListener("blur", () => { const n = amount($(id).value); $(id).value = n ? n.toLocaleString("en-IN") : ""; }));
  $(`${p}-reg`).addEventListener("blur", () => { $(`${p}-reg`).value = $(`${p}-reg`).value.toUpperCase().trim(); });
  $(`${p}-zd`).querySelectorAll("button").forEach(b => b.addEventListener("click", () => {
    zeroDep[p] = b.dataset.v === "1";
    $(`${p}-zd`).querySelectorAll("button").forEach(x => x.setAttribute("aria-pressed", x === b));
  }));
}

function readCar(p) {
  return {
    make_model: $(`${p}-make`).value.trim(),
    reg_no: $(`${p}-reg`).value.trim(),
    first_registration_date: $(`${p}-first`).value,
    city: $(`${p}-city`).value.trim(),
    start_date: $(`${p}-start`).value,
    idv_inr: amount($(`${p}-idv`).value),
    base_od_premium_inr: amount($(`${p}-od`).value),
    ncb_percent: +$(`${p}-ncb`).value,
    zero_dep_addon: zeroDep[p],
  };
}

/** The quick checks, before anything is sent. The backend checks everything again and says what is wrong. */
function carProblem(p, car) {
  if (car.make_model.length < 2) return [`${p}-make`, "Type the car's make and model, for example Maruti Swift."];
  if (!REG.test(car.reg_no.toUpperCase().replace(/[^A-Z0-9]/g, ""))) return [`${p}-reg`, "That registration number doesn't look right. Type it as on the number plate, for example MH-12-AB-1234."];
  if (!car.first_registration_date) return [`${p}-first`, "Add the date the car was first registered. It's on the RC."];
  if (car.city.length < 2) return [`${p}-city`, "Add the city where the car is usually kept, for example Pune."];
  if (!car.start_date) return [`${p}-start`, "Add the day the policy starts."];
  if (!car.idv_inr) return [`${p}-idv`, "Add the insured value (IDV) from your policy schedule, for example 5,20,000."];
  if (!car.base_od_premium_inr) return [`${p}-od`, "Add the own-damage premium from your policy schedule, for example 9,000."];
  return null;
}

/** Which field a message from the backend is about. */
function fieldFor(message, p) {
  const m = message.toLowerCase();
  const by = [["first registration", "first"], ["registration", "reg"], ["make and model", "make"], ["city", "city"], ["idv", "idv"], ["insured value", "idv"],
    ["own-damage", "od"], ["no-claim", "ncb"], ["zero-dep", "zd"], ["polic", "start"], ["car", "reg"]];
  const hit = by.find(([word]) => m.includes(word));
  return hit ? `${p}-${hit[1]}` : null;
}

// =====================================================================
// Your cars
// =====================================================================
function coverState(p) {
  const t = todayISO();
  return t < p.start_date ? `Starts ${niceDate(p.start_date)}` : t > p.end_date ? "Cover ended" : "";
}

function carStatus(c) {
  return c.needs_you ? `<span class="chip solid">${c.needs_you === 1 ? "A claim needs you" : `${c.needs_you} claims need you`}</span>`
    : c.open ? `<span class="chip">${plural(c.open, "claim")} in progress</span>`
    : c.total ? `<span class="chip line">${plural(c.total, "past claim")}</span>` : `<span class="chip line">No claims</span>`;
}

function renderCars() {
  const { customer, policies } = me;
  $("cars-title").textContent = `Hi ${firstName()}`;
  $("cars-who").innerHTML = `${esc(customer.email)}${customer.phone ? ` · ${esc(customer.phone)}` : ""} · Customer ID <span class="num">${esc(customer.customer_id)}</span>`;
  $("cars-note").classList.toggle("hidden", !carsNote);
  $("cars-note-text").textContent = carsNote;
  carsNote = "";
  // the cars that need the customer first; otherwise in the order they were added
  const cars = policies.slice().sort((a, b) => (b.claims.needs_you > 0) - (a.claims.needs_you > 0));
  $("car-list").innerHTML = cars.map(p => {
    const state = coverState(p);
    return `<a class="car-card${p.policy_no === justAdded ? " new" : ""}" href="#car/${p.policy_no}">
      <span class="car-top">${tile("car")}<span><b>${esc(p.vehicle.make_model)}</b><small>Policy ${p.policy_no}</small></span>${icon("next")}</span>
      ${plate(p.vehicle.reg_no)}
      <span class="car-meta"><small>${state || `Covered until ${niceDate(p.end_date)}`}</small>${carStatus(p.claims)}</span></a>`;
  }).join("");
  justAdded = null;
  $("cars-title").focus({ preventScroll: true });
}

/** From the start page: "File an accident claim". The car comes first. */
function startWith(type) {
  pendingType = type;
  if (!token) {
    resume = "cars";
    loginNote("Log in first, then pick the car the claim is about. New here? Create an account and add your car.");
    location.hash = "login";
  } else if (me && me.policies.length === 1) {
    resetFileForm();
    location.hash = `file/${me.policies[0].policy_no}/type`;
  } else {
    carsNote = "Which car is it about? Open it, then choose File a claim.";
    location.hash = "cars";
  }
}

// ---------- Add Vehicle Insurance ----------
function renderAddCar() {
  $("ac-car-fields").innerHTML = carFields("ac");
  carFieldsReady("ac");
  $("ac-err").textContent = "";
  document.querySelector("#view-add-car h1").focus({ preventScroll: true });
}

$("ac-form").addEventListener("submit", async e => {
  e.preventDefault();
  $("ac-err").textContent = "";
  const car = readCar("ac"), bad = carProblem("ac", car);
  if (bad) return fieldError("ac-err", ...bad);
  const btn = $("ac-go");
  btn.disabled = true; btn.textContent = "Adding…";
  try {
    const p = await api("/my/policies", car, keyFor("add-car", car));
    keyDone("add-car");
    justAdded = p.policy_no;
    carsNote = `Your ${p.vehicle.make_model} is added as policy ${p.policy_no}.`;
    location.hash = "cars";
  } catch (err) {
    fieldError("ac-err", fieldFor(err.message, "ac"), err.message);
  } finally { btn.disabled = false; btn.textContent = "Add this car"; }
});

// ---------- one car: its cover and its claims ----------
function renderCarPage(no) {
  const pol = myPolicy(no);
  if (!pol) { carsNote = "We couldn't find that car in your account."; return location.replace("#cars"); }
  const state = coverState(pol);
  $("car-page").innerHTML = `<a class="back-link" href="#cars">${icon("left")}Your cars</a>
    <div class="page-head">
      <div><h1 tabindex="-1">${esc(pol.vehicle.make_model)}</h1><p class="car-id">${plate(pol.vehicle.reg_no)}<span class="muted">Policy ${pol.policy_no}</span></p></div>
      <a class="btn" href="#file/${pol.policy_no}/type" onclick="resetFileForm()">File a claim${icon("right")}</a>
    </div>
    <dl class="cover">
      <div><dt>Covered</dt><dd>${niceDate(pol.start_date)} to ${niceDate(pol.end_date)}${state ? `<small>${state}</small>` : ""}</dd></div>
      <div><dt>Insured value</dt><dd>${inr(pol.idv_inr)}</dd></div>
      <div><dt>No-claim bonus</dt><dd>${pol.ncb_percent ? `${pol.ncb_percent}%` : "None yet"}</dd></div>
      <div><dt>Zero-dep add-on</dt><dd>${pol.zero_dep_addon ? "Yes" : "No"}</dd></div>
    </dl>
    <h2 class="claims-title">Claims on this car</h2>
    <div id="car-claims"><p class="muted">Loading…</p></div>`;
  document.querySelector("#car-page h1").focus({ preventScroll: true });
  loadClaims(pol, focusClaim);
  focusClaim = null;
}

async function ensureGarages() {
  if (!garages.length) garages = (await api("/garages").catch(() => ({ garages: [] }))).garages;
}

// ---------- home: the example payout (worked out with the real rules) ----------
const EXAMPLE = [
  { id: "bumper", name: "Front bumper", asks: 9000, pays: 4500, why: "Plastic and rubber lose half their value to wear, so we pay half the price of a new part." },
  { id: "bonnet", name: "Bonnet", asks: 12000, pays: 10200, why: "Metal goes by the car's age. At 2 years and 7 months, 15% comes off." },
  { id: "wing", name: "Paint", asks: 6000, pays: 4500, why: "A quarter comes off paint, whatever the car's age." },
  { id: "labour", name: "Labour", asks: 5000, pays: 5000, why: "The garage's work is paid in full." },
  { id: "share", name: "Your share", asks: null, pays: -1000, why: YOUR_SHARE },
];
function showExample(id) {
  $("scene").dataset.on = id;
  document.querySelectorAll("#example button").forEach(b => b.setAttribute("aria-pressed", b.dataset.id === id));
  $("example-why").textContent = EXAMPLE.find(l => l.id === id).why;
}
$("example").innerHTML = EXAMPLE.map(l => `
  <button type="button" data-id="${l.id}" onclick="showExample('${l.id}')" onmouseenter="showExample('${l.id}')" onfocus="showExample('${l.id}')">
    <span>${l.name}</span><span class="num muted">${l.asks ? inr(l.asks) : ""}</span><span class="num">${l.pays < 0 ? "−" : ""}${inr(Math.abs(l.pays))}</span></button>`).join("");
showExample("bumper");

// ---------- home: documents per claim type ----------
const FILE_A = { accident: "File an accident claim", theft: "Report a stolen car", flood: "File a flood or storm claim", glass: "File a broken glass claim", fire: "File a fire claim" };
function showNeeds(type) {
  $("needs-types").innerHTML = Object.entries(CLAIM_TYPES).map(([id, t]) =>
    `<button type="button" role="tab" id="need-${id}" aria-selected="${id === type}" onclick="showNeeds('${id}');$('need-${id}').focus()">${icon(id)}${t.name}</button>`).join("");
  $("needs-docs").innerHTML = `<ul>${DOCS_BY_TYPE[type].map(d => `<li>${tile(DOCS[d].icon)}<div><b>${DOCS[d].name}</b><span>${DOCS[d].hint}</span></div></li>`).join("")}</ul>
    <button type="button" class="btn" onclick="startWith('${type}')">${FILE_A[type]}${icon("right")}</button>`;
}

// ---------- home: what comes off for wear ----------
// The same rates as backend/rules.py (tests/test_pages.py compares the two). Metal goes by the car's age in months.
const WEAR = { plastic: 50, fibreglass: 30, paint: 25, glass: 0, labour: 0 };
const METAL = [[6, 0], [12, 5], [24, 10], [36, 15], [48, 25], [60, 35], [null, 40]];
const metalWear = months => METAL.find(([upTo]) => upTo === null || months <= upTo)[1];
const PART_NAMES = { plastic: "Plastic and rubber", metal: "Metal", fibreglass: "Fibreglass", paint: "Paint", glass: "Glass", labour: "Labour" };
const ageText = m => { const y = Math.floor(m / 12), r = m % 12; return [y && plural(y, "year"), (r || !y) && plural(r, "month")].filter(Boolean).join(" "); };

/** One bar per kind of part. `rates` is { part: percent }. */
const wearBars = rates => Object.keys(PART_NAMES).filter(p => p in rates).map(p => `
  <div class="wear-row"><span>${PART_NAMES[p]}</span><span class="wear-bar"><i style="width:${rates[p] * 1.6}%"></i><b>${rates[p] ? `${rates[p]}%` : "Nothing"}</b></span></div>`).join("");

function renderWear() {
  const months = +$("age").value;
  $("age-out").textContent = months === 72 ? "6 years or more" : ageText(months);
  $("wear-list").innerHTML = wearBars({ ...WEAR, metal: metalWear(months) });
}


// =====================================================================
// Filing a claim, for one of the customer's cars
// =====================================================================
const STEP_LABELS = { type: "What happened", details: "When and how", repair: "Repair", payout: "Payout", docs: "Documents", review: "Check and send" };
const stepList = () => ["type", "details", F.type === "theft" ? "payout" : "repair", "docs", "review"];
const say = msg => { $("wiz-err").textContent = msg || ""; };
const stepUrl = name => `#file/${policy.policy_no}/${name}`;

/** #file/MP-1003/details: the car comes from the address, so a reload or the Back button keeps it. */
async function openFile(no, step) {
  const pol = myPolicy(no);
  if (!pol) { carsNote = "We couldn't find that car in your account."; return location.replace("#cars"); }
  if (sent && step !== "done") resetFileForm();                // a filed claim is never sent twice
  if (!policy || policy.policy_no !== pol.policy_no) {
    resetFileForm();
    F.type = pendingType;
  }
  pendingType = null;
  policy = pol;
  await ensureGarages();
  $("incident-date").max = todayISO();
  $("wizard").classList.toggle("hidden", !!sent);
  $("file-done").classList.toggle("hidden", !sent);
  if (sent) return;
  at = allowedStep(step || at);
  if (step !== at) history.replaceState(null, "", stepUrl(at));
  renderStep();
}
const openStep = name => { if (location.hash === stepUrl(name)) route(); else location.hash = stepUrl(name).slice(1); };

/** What is still missing on a page, in words. Empty when it is complete. */
function problem(name) {
  if (name === "type") return F.type ? "" : "Pick what happened to continue.";
  if (name === "details") {
    const d = $("incident-date").value;
    if (!d) return "Add the day it happened.";
    if (d > todayISO()) return "The date can't be in the future.";
    if ($("description").value.trim().length < 5) return "Add a line about what happened. It helps our team move faster.";
  }
  if (name === "repair") {
    if (!F.repair) return "Choose one: send a quotation, or pick a garage.";
    if (F.repair === "garage") return F.garageId ? "" : "Pick a garage from the list.";
    if (!F.quote) return "Attach the garage's quotation (PDF or photo).";
    if (!$("quote-garage").value) return "Tell us which garage gave you the quotation.";
    if ($("quote-garage").value === "OTHER" && $("other-garage").value.trim().length < 3) return "Type the garage's name as printed on the quotation.";
    if (!$("quote-confirm").checked) return "Please confirm that the garage's name is on the quotation. Our surveyor checks it.";
  }
  if (name === "docs") {
    const missing = requiredDocs().filter(d => !F.docs.has(d));
    if (missing.length) return `Still needed: ${andList(missing.map(d => DOCS[d].short))}. Tick each one you have.`;
  }
  return "";
}

/** A page opens once every page before it is complete. */
function allowedStep(name) {
  const list = stepList();
  const firstOpen = list.findIndex(s => s === "review" || problem(s));
  return list[Math.min(Math.max(list.indexOf(name), 0), firstOpen)];
}

function renderStep() {
  const list = stepList();
  const i = list.indexOf(at);
  if (at === "review") checked = true;
  document.querySelectorAll(".step").forEach(el => el.classList.toggle("hidden", el.dataset.step !== at));
  $("steps").innerHTML = list.map((s, n) => {
    const open = n !== i && (n < i || checked) && allowedStep(s) === s;
    const mark = `<span class="mark">${open ? icon("check") : n + 1}</span><span>${STEP_LABELS[s]}</span>`;
    return `<li class="${n === i ? "on" : open ? "done" : ""}" ${n === i ? 'aria-current="step"' : ""}>${open ? `<a href="${stepUrl(s)}">${mark}</a>` : mark}</li>`;
  }).join("");
  $("wiz-count").textContent = `Step ${i + 1} of ${list.length}`;
  $("wiz").classList.toggle("last", at === "review");
  $("btn-back").innerHTML = i ? `${icon("left")}Back` : `${icon("left")}Your car`;
  $("btn-next").disabled = false;
  $("btn-next").innerHTML = at === "review" ? "Submit claim" : `Continue${icon("right")}`;
  say(notice);
  notice = "";
  ({ type: renderTypes, details: renderChecks, repair: renderRepair, payout: renderTheftPayout, docs: renderDocs, review: renderReview }[at] || (() => {}))();
  renderSum();
  const h = document.querySelector(`.step[data-step="${at}"] h1`);
  h.tabIndex = -1;
  h.focus({ preventScroll: true });
}

function back() {
  const list = stepList(), i = list.indexOf(at);
  if (i) openStep(list[i - 1]); else location.hash = `car/${policy.policy_no}`;
}

/** Move on only when this page is complete. After a change from the last page, go straight back there. */
async function next() {
  say("");
  if (at === "review") return submitClaim();
  const msg = problem(at);
  if (msg) return say(msg);
  const list = stepList();
  openStep(checked ? allowedStep("review") : list[list.indexOf(at) + 1]);
}

/** The panel beside the form: what we know so far. */
function renderSum() {
  const g = F.type && F.type !== "theft" && F.repair ? garageForClaim() : null;
  const rows = [
    F.type && ["What happened", typeName(F.type)],
    $("incident-date").value && ["When", niceDate($("incident-date").value)],
    g && (g.name || F.quote) && ["Repair", `${esc(g.name || "Your garage")}${F.repair === "quote" && F.quote ? "<small>Quotation attached</small>" : ""}`],
    F.type && F.docs.size && ["Documents", `${requiredDocs().filter(d => F.docs.has(d)).length} of ${requiredDocs().length} ready`],
  ].filter(Boolean);
  $("sum").innerHTML = `<h2>Your claim</h2>
    <div class="sum-car"><b>${esc(policy.vehicle.make_model)}</b>${plate(policy.vehicle.reg_no)}<small>Policy ${policy.policy_no}</small></div>
    ${rows.length ? `<dl>${rows.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("")}</dl>` : `<p>It takes about three minutes. Have the garage's quotation at hand if you have one.</p>`}
    <p class="sum-note">${icon("lock")}<span>Nothing is sent until you press Submit claim.</span></p>`;
}

// ---------- what happened ----------
function renderTypes() {
  $("type-tiles").innerHTML = Object.entries(CLAIM_TYPES).map(([id, t]) => `
    <button type="button" class="row-btn" aria-pressed="${F.type === id}" onclick="pickType('${id}')">
      ${tile(id)}<span><b>${t.name}</b><small>${t.sub}</small></span>${icon("next")}</button>`).join("");
}

function pickType(t) {
  if (F.type !== t) { F.type = t; F.docs = new Set(); if (F.repair === "quote" && F.quote && t !== "theft") F.docs.add("REPAIR_ESTIMATE"); }
  renderTypes();
  setTimeout(next, 180);  // one tap is the answer, so move on
}

// ---------- when and how ----------
function quickDate(daysAgo) {
  const d = new Date(); d.setDate(d.getDate() - daysAgo);
  $("incident-date").value = isoDay(d);
  renderCoverNote();
  renderSum();
}

/** A policy covers what happens while it runs. Say so before the claim is sent, not after. */
function renderCoverNote() {
  const d = $("incident-date").value;
  const out = !!(policy && d && (d < policy.start_date || d > policy.end_date));
  $("cover-note").classList.toggle("hidden", !out);
  if (out) $("cover-note-text").textContent = `This car's policy runs from ${niceDate(policy.start_date)} to ${niceDate(policy.end_date)}, so something that happened on ${niceDate(d)} is most likely not covered. You can still send the claim, and one of our specialists will look at it.`;
}

function renderChecks() {
  document.querySelectorAll(".yn").forEach(row => row.querySelectorAll("button").forEach(b =>
    b.setAttribute("aria-pressed", F.dec[row.dataset.key] === (b.dataset.v === "1"))));
  $("dec-note").classList.toggle("hidden", F.dec.licence && !F.dec.alcohol && !F.dec.commercial);
  renderCoverNote();
  $("desc-count").textContent = `${$("description").value.length} of 500`;
}
document.querySelectorAll(".yn button").forEach(b => b.addEventListener("click", () => {
  F.dec[b.closest(".yn").dataset.key] = b.dataset.v === "1";
  renderChecks();
}));

// ---------- repair: a quotation, or one of our garages ----------
const sortedGarages = () => {
  const city = policy ? policy.city : "";
  return garages.slice().sort((a, b) => (b.city === city) - (a.city === city) || (b.network - a.network) || a.name.localeCompare(b.name));
};

function renderRepair() {
  $("ch-quote").setAttribute("aria-pressed", F.repair === "quote");
  $("ch-garage").setAttribute("aria-pressed", F.repair === "garage");
  $("quote-panel").classList.toggle("hidden", F.repair !== "quote");
  $("garage-panel").classList.toggle("hidden", F.repair !== "garage");
  if (!$("quote-garage").options.length) {
    $("quote-garage").innerHTML = `<option value="">Choose the garage</option>` + sortedGarages().map(g =>
      `<option value="${g.garage_id}">${esc(g.name)}, ${esc(g.city)}${g.network ? " (cashless)" : ""}</option>`).join("") +
      `<option value="OTHER">Another garage, not in this list</option>`;
    const cities = [...new Set(garages.map(g => g.city))].sort();
    $("garage-city").innerHTML = `<option value="">All cities</option>` + cities.map(c => `<option ${policy && c === policy.city ? "selected" : ""}>${esc(c)}</option>`).join("");
  }
  if (F.repair === "garage") renderGarages();
}

function setRepair(mode) {
  F.repair = mode;
  // the uploaded quotation is the repair estimate; a garage still to quote isn't (yet)
  if (mode === "quote" && F.quote) F.docs.add("REPAIR_ESTIMATE"); else F.docs.delete("REPAIR_ESTIMATE");
  say("");
  renderRepair();
  renderSum();
}

function renderGarages() {
  const city = $("garage-city").value;
  const list = sortedGarages().filter(g => (!city || g.city === city) && (!$("cashless-only").checked || g.network));
  $("garage-cards").innerHTML = list.length ? list.map(g => `
    <div class="garage ${F.garageId === g.garage_id ? "on" : ""}">
      <button type="button" aria-pressed="${F.garageId === g.garage_id}" onclick="pickGarage('${g.garage_id}')">
        <span><b>${esc(g.name)}</b><small>${esc(g.address || [g.area, g.city].filter(Boolean).join(", "))}</small>${g.hours ? `<small>${esc(g.hours)}</small>` : ""}</span>
        <span class="chip ${g.network ? "" : "line"}">${g.network ? "Cashless" : "Pay and claim back"}</span><span class="dot"></span></button>
      ${g.phone ? `<a class="link" href="tel:${g.phone.replace(/\s/g, "")}">${icon("phone")}${esc(g.phone)}</a>` : ""}
    </div>`).join("") : `<div class="empty"><b>No garage matches</b>Try "All cities", or switch off "Cashless only".</div>`;
}

function pickGarage(id) {
  F.garageId = id;
  say("");
  renderGarages();
  renderSum();
}

async function handleQuoteFile(file) {
  say("");
  if (!file) return;
  const bad = fileProblem(file);
  if (bad) return say(bad);
  try {
    F.quote = { name: file.name, type: file.type, size: file.size, dataUrl: await readFile(file) };
  } catch (e) { return say(e.message); }
  if (F.type !== "theft") F.docs.add("REPAIR_ESTIMATE");
  renderQuote();
  renderSum();
}

function renderQuote() {
  $("drop").classList.toggle("hidden", !!F.quote);
  $("quote-preview").classList.toggle("hidden", !F.quote);
  if (!F.quote) return;
  $("quote-preview").innerHTML = `${F.quote.type.startsWith("image/") ? `<img src="${F.quote.dataUrl}" alt="Your quotation">` : tile("file")}
    <div><b>${esc(F.quote.name)}</b><span class="muted small">${fileSize(F.quote.size)}, attached</span></div>
    <button type="button" class="btn quiet s" onclick="removeQuote()">Replace</button>`;
}

function removeQuote() {
  F.quote = null;
  F.docs.delete("REPAIR_ESTIMATE");
  $("quote-file").value = "";
  renderQuote();
  renderSum();
}

$("quote-file").addEventListener("change", e => handleQuoteFile(e.target.files[0]));
["dragenter", "dragover"].forEach(ev => $("drop").addEventListener(ev, e => { e.preventDefault(); $("drop").classList.add("over"); }));
["dragleave", "drop"].forEach(ev => $("drop").addEventListener(ev, e => { e.preventDefault(); $("drop").classList.remove("over"); }));
$("drop").addEventListener("drop", e => handleQuoteFile(e.dataTransfer.files[0]));
$("quote-garage").addEventListener("change", () => { $("other-garage-wrap").classList.toggle("hidden", $("quote-garage").value !== "OTHER"); renderSum(); });
$("garage-city").addEventListener("change", renderGarages);
$("cashless-only").addEventListener("change", renderGarages);

// ---------- the payout, line by line ----------
/** Every line opens to say why. `approved` is the amount a surveyor settled on, when it differs. */
function statement(p, { total = "You receive", approved = null } = {}) {
  const line = (name, sub, amount, why) => `<details class="st"><summary><span>${esc(name)}${sub ? `<small>${sub}</small>` : ""}</span><span class="num">${amount}</span>${icon("down")}</summary><p>${esc(why)}</p></details>`;
  const lines = p.lines.length
    ? p.lines.map(l => line(l.item || cap(l.part_type), `${cap(l.part_type)}, ${inr(l.amount_inr)}${l.dep_rate ? ` less ${Math.round(l.dep_rate * 100)}%` : ""}`, inr(l.payable_inr), l.why))
    : [line("Insured value of your car", "", inr(p.idv_inr), "Your policy insures the car for this amount. It is what we pay when a car is stolen.")];
  const set = approved != null && approved !== p.payable_inr;
  return `<div class="statement">${lines.join("")}${line("Your share", "", `−${inr(p.deductible)}`, YOUR_SHARE)}
    ${p.capped ? line("The most your policy pays", "", inr(p.idv_inr), "A payout can't be more than the insured value of your car.") : ""}
    ${set ? line("Worked out with these rates", "", inr(p.payable_inr), "Our surveyor then settled on the amount below after looking at the repair.") : ""}
    <div class="st-total"><span>${total}</span><span class="num">${inr(set ? approved : p.payable_inr)}</span></div>
    ${leftToPay(p, set ? approved : p.payable_inr)}</div>`;
}

/** Who gets the money of an approved claim: a cashless garage, else the customer. */
function paysWhom(c) {
  const g = garages.find(x => x.garage_id === c.garage_id);
  return c.claim_type === "theft" ? "You receive" : g && g.network ? "We pay the garage" : "We pay you back";
}

/** What is left of the garage's bill for the customer. It can be a lot more than the fixed ₹1,000. */
function leftToPay(p, pays) {
  const bill = p.lines.reduce((sum, l) => sum + l.amount_inr, 0), left = bill - pays;
  if (!pays || left <= 0) return "";
  const why = pays !== p.payable_inr || p.capped || left <= p.deductible ? "" : ": your ₹1,000 share and what comes off for wear";
  return `<p class="st-left">The garage's quotation is ${inr(bill)} in all. Your part of it is ${inr(left)}${why}.</p>`;
}

const theftPreview = () => api("/payout-preview", { policy_no: policy.policy_no, claim_type: "theft", incident_date: $("incident-date").value, estimate: [] });

async function renderTheftPayout() {
  const box = $("theft-breakdown");
  box.innerHTML = `<p class="muted">Working it out…</p>`;
  try { box.innerHTML = statement(await theftPreview()); } catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}

// ---------- documents ----------
/** Required now. With "I need a garage" the quotation can't exist yet, so it's asked for after filing. */
function requiredDocs() {
  return (DOCS_BY_TYPE[F.type] || []).filter(d => !(d === "REPAIR_ESTIMATE" && F.repair === "garage"));
}

function renderDocs() {
  $("doc-tiles").innerHTML = DOCS_BY_TYPE[F.type].map(d => {
    const info = DOCS[d];
    if (d === "REPAIR_ESTIMATE" && F.repair === "garage")
      return `<div class="row-btn later">${tile(info.icon)}<span><b>${info.name}</b><small>Your garage gives you this once they have seen the car. Upload it from your car's page then.</small></span><span class="chip line">Later</span></div>`;
    const fromQuote = d === "REPAIR_ESTIMATE" && F.quote;
    return `<button type="button" class="row-btn" role="checkbox" aria-checked="${F.docs.has(d)}" ${fromQuote ? "disabled" : `onclick="toggleDoc('${d}')"`}>
      ${tile(info.icon)}<span><b>${info.name}</b><small>${fromQuote ? `Attached: ${esc(F.quote.name)}` : info.hint}</small></span><span class="box">${icon("check")}</span></button>`;
  }).join("");
}

function toggleDoc(d) {
  F.docs.has(d) ? F.docs.delete(d) : F.docs.add(d);
  say("");
  renderDocs();
  renderSum();
}


// ---------- check and send ----------
function garageForClaim() {
  if (F.type === "theft") return { id: "NONE", name: "No repair (theft)", network: false };
  const id = F.repair === "quote" ? $("quote-garage").value : F.garageId;
  if (id === "OTHER") return { id, name: $("other-garage").value.trim(), network: false };
  const g = garages.find(x => x.garage_id === id);
  return { id, name: g ? g.name : "", network: !!(g && g.network) };
}

function renderReview() {
  const g = garageForClaim();
  const checks = [F.dec.licence ? "Valid licence" : "No valid licence", F.dec.alcohol ? "alcohol or drugs involved" : "no alcohol or drugs", F.dec.commercial ? "used commercially" : "private use"];
  const rows = [
    ["Car", `${esc(policy.vehicle.make_model)}<small>${esc(policy.vehicle.reg_no)}, policy ${policy.policy_no}</small>`, null],
    ["What happened", typeName(F.type), "type"],
    ["When and how", `${niceDate($("incident-date").value)}<small>${esc($("description").value.trim())}</small><small>${andList(checks)}</small>`, "details"],
    F.type !== "theft" && ["Repair", `${esc(g.name)}<small>${F.repair === "quote" ? `Quotation attached: ${esc(F.quote.name)}` : "They will quote the repair"}</small>`, "repair"],
    ["Documents", DOCS_BY_TYPE[F.type].map(d => (F.docs.has(d) ? DOCS[d].name : `${DOCS[d].name} <span class="muted">(later)</span>`)).join("<br>"), "docs"],
  ].filter(Boolean);
  $("review-list").innerHTML = rows.map(([k, v, s]) =>
    `<div><dt>${k}</dt><dd>${v}</dd><dd>${s ? `<a class="link" href="${stepUrl(s)}" aria-label="Change: ${k}">Change</a>` : ""}</dd></div>`).join("");
  renderExplainer(g);
}

/** How the payout will be worked out, with the real rates for this car from the backend's own calculator. */
async function renderExplainer(g) {
  const box = $("payout-explainer");
  box.innerHTML = "";
  if (F.type === "theft") {
    const p = await theftPreview().catch(() => null);
    if (p) box.innerHTML = `<section class="explain"><h2>You receive ${inr(p.payable_inr)}</h2><p>That is your car's insured value of ${inr(p.idv_inr)}, minus your ₹1,000 share. A senior reviewer checks the claim first.</p></section>`;
    return;
  }
  let p = null;
  try {
    p = await api("/payout-preview", { policy_no: policy.policy_no, claim_type: F.type, incident_date: $("incident-date").value,
      estimate: Object.keys(PART_NAMES).map(part => ({ item: part, part_type: part, amount_inr: 1000 })) });
  } catch { if (!policy) return; /* the form still works without the rates */ }
  const stake = ncbAtStake(policy);
  box.innerHTML = `<section class="explain">
    <h2>How we'll work out your payout</h2>
    ${!p ? "" : p.zero_dep_applied ? `<p>Your zero-dep add-on applies, so nothing comes off for wear. Only your ₹1,000 share does.</p>`
      : `<p>Our surveyor prices each part, then this much comes off for wear. These are the real rates for your car. Your ₹1,000 share comes off at the end.</p>
      <div class="wear-list">${wearBars(Object.fromEntries(p.lines.map(l => [l.part_type, Math.round(l.dep_rate * 100)])))}</div>`}
    <ul>
      <li>${icon("garage")}<span>${g.network ? `${esc(g.name)} is in our network, so the repair is cashless. They bill us directly.` : `${esc(g.name || "This garage")} isn't in our network. You pay the garage and we pay our part back to you.`}</span></li>
      ${stake > 0 ? `<li>${icon("info")}<span>A paid claim resets your no-claim bonus, worth ${inr(stake)} at renewal. If the payout turns out smaller than that, we ask you before going ahead.</span></li>` : ""}
    </ul></section>`;
}

async function submitClaim() {
  const open = stepList().find(s => s !== "review" && problem(s));
  if (open) return openStep(open);
  const btn = $("btn-next");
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
  btn.disabled = true; btn.textContent = "Sending…";
  try {
    const c = await api("/claims", body, keyFor("file", body));   // a second press, or a retry, files it once
    keyDone("file");
    renderDone(c, g);
    sent = c.claim_id;
    location.replace(stepUrl("done"));
  } catch (e) {
    btn.disabled = false; btn.textContent = "Submit claim";
    say(e.message);
  }
}

function renderDone(c, g) {
  const info = statusInfo(c.status, { claim_type: F.type, estimate: [] });
  const missing = c.missing_documents.filter(d => d !== "REPAIR_ESTIMATE");
  const toDo = [
    F.repair === "garage" && c.missing_documents.includes("REPAIR_ESTIMATE") && `Take the car to ${g.name}. When they give you the quotation, upload it from your car's page.`,
    missing.length && `Send us your ${andList(missing.map(d => DOCS[d].short))}.`,
  ].filter(Boolean);
  const payout = c.status === "FAST_TRACK_APPROVED" || F.type === "theft";
  $("file-done").innerHTML = `<section class="sent">
    <span class="tile">${icon("check")}</span>
    <h1>Your claim is in</h1>
    <p class="lead">Your claim number is <b class="num">${c.claim_id}</b>, for your ${esc(policy.vehicle.make_model)}.</p>
    <p class="lead">${info.title}. ${info.next}</p>
    ${toDo.length || payout ? `<dl>${payout ? `<div><dt>Expected payout</dt><dd>${inr(c.estimated_payable_inr)}</dd></div>` : ""}${toDo.length ? `<div><dt>Next from you</dt><dd>${toDo.map(esc).join("<br>")}</dd></div>` : ""}</dl>` : ""}
    <div class="sent-btns"><button class="btn" onclick="trackJustFiled('${c.claim_id}')">Follow this claim${icon("right")}</button>
      <a class="btn quiet" href="#cars">Your cars</a></div></section>`;
}

function trackJustFiled(claimId) {
  focusClaim = claimId;
  location.hash = `car/${policy.policy_no}`;
}

function resetFileForm() {
  policy = null; checked = false; sent = null; at = "type"; notice = "";
  Object.assign(F, emptyClaim());
  ["description", "incident-date", "other-garage", "quote-file"].forEach(id => { $(id).value = ""; });
  $("quote-confirm").checked = false; $("cashless-only").checked = false; $("quote-garage").innerHTML = "";
  $("other-garage-wrap").classList.add("hidden");
  renderQuote();
}

// =====================================================================
// A car's claims
// =====================================================================
async function loadClaims(pol, focusId = null) {
  const box = $("car-claims");
  try {
    const { claims } = await api(`/claims?policy_no=${encodeURIComponent(pol.policy_no)}`);
    await ensureGarages();
    // the one just filed first, then those that need the customer, then newest
    const needsYou = c => (statusInfo(c.status, c).you ? 1 : 0);
    claims.sort((a, b) => (b.claim_id === focusId) - (a.claim_id === focusId) || needsYou(b) - needsYou(a) || b.reported_at.localeCompare(a.reported_at));
    box.innerHTML = claims.length ? claims.map((c, i) => claimCard(c, pol, !i)).join("")
      : `<div class="empty">${tile("shield")}<b>No claims on this car</b>We hope it stays that way, ${esc(firstName())}.</div>`;
    claims.forEach(c => fillPayout(c, pol));
  } catch (e) {
    box.innerHTML = `<p class="err">${esc(e.message)}</p>`;
  }
}

/** After the customer did something on a claim: the car's counts and its claims again. */
async function refreshCar(claimId) {
  const no = location.hash.split("/")[1];
  try { await loadMe(); } catch { return; }
  const pol = myPolicy(no);
  if (pol) loadClaims(pol, claimId);
}

function stages(info) {
  return `<ol class="stages">${STAGES.slice(0, info.final ? 3 : 4).map((s, i) =>
    `<li class="${i < info.done ? "done" : i === info.done ? "on" : ""}" ${i === info.done ? 'aria-current="step"' : ""}><span class="mark">${i < info.done ? icon(info.final && i === 2 ? "x" : "check") : i + 1}</span>${i === 2 && info.final ? info.label : s}</li>`).join("")}</ol>`;
}

function claimCard(c, pol, open) {
  const info = statusInfo(c.status, c);
  const g = c.claim_type === "theft" || info.final ? null : garages.find(x => x.garage_id === c.garage_id);
  const amount = info.final ? null : c.approved_amount_inr;
  const paid = c.status === "SETTLED";
  return `<details class="claim" id="card-${c.claim_id}" ${open ? "open" : ""}>
    <summary><span><b>${typeName(c.claim_type)}</b> on ${niceDate(c.incident_date)}<small class="num">${c.claim_id}</small></span><span class="chip ${info.you ? "solid" : ""}">${info.label}</span>${icon("down")}</summary>
    <div class="claim-in">
      <div class="claim-main">
        <h2>${amount ? `${paid ? "Paid" : "Approved"}: ${inr(amount)}` : info.title}</h2>
        <p class="lead">${info.next}</p>
        ${stages(info)}
        ${needFromYou(c, pol, g)}
        <details class="more" ontoggle="if(this.open)loadTimeline('${c.claim_id}')"><summary>Everything that has happened${icon("down")}</summary><div id="tl-${c.claim_id}" class="muted">Loading…</div></details>
      </div>
      <div class="claim-side">
        <section><h3>${paid ? "What we paid" : amount ? "What we pay" : "Your payout"}</h3>
          <div id="pay-${c.claim_id}" class="muted">${info.final ? "We don't pay anything on this claim." : awaitingPricing(c) ? "You'll see it here, line by line, once the repair is priced." : "Working it out…"}</div></section>
        ${g ? `<section><h3>Repair</h3><p><b>${esc(g.name)}</b><small>${esc([g.area, g.city].filter(Boolean).join(", "))}</small>
          <small>${g.network ? "Cashless: they bill us directly" : "You pay them, we pay our part back to you"}</small></p>
          ${g.phone ? `<a class="link" href="tel:${g.phone.replace(/\s/g, "")}">${icon("phone")}${esc(g.phone)}</a>` : ""}</section>` : ""}
        ${c.has_quotation ? `<p class="got">${icon("check")}We have the garage's quotation</p>` : ""}
      </div>
    </div></details>`;
}

/** The one thing we are waiting for, when we are waiting for the customer. */
function needFromYou(c, pol, g) {
  const id = c.claim_id;
  const missing = missingDocs(c);
  if (c.status === "DOCS_PENDING" && missing.length) {
    const papers = missing.filter(d => d !== "REPAIR_ESTIMATE");
    return `<section class="need">
      ${papers.length ? `<h3>Send us ${papers.length === 1 ? "this" : "these"}</h3>
        ${papers.map(d => `<label class="tick"><input type="checkbox" class="send-doc" data-claim="${id}" value="${d}"><span><b>${DOCS[d].name}</b><small>${DOCS[d].hint}</small></span></label>`).join("")}
        <button class="btn" onclick="sendDocs('${id}')">I've sent ${papers.length === 1 ? "it" : "these"}</button>` : ""}
      ${missing.includes("REPAIR_ESTIMATE") ? `<h3>Upload the garage's quotation</h3>
        <label class="drop"><input type="file" class="sr" id="up-${id}" accept="application/pdf,image/png,image/jpeg,image/webp" onchange="$('up-name-${id}').textContent = this.files[0] ? this.files[0].name : 'Choose a file'"><span class="tile">${icon("upload")}</span><b id="up-name-${id}">Choose a file</b><span class="muted small">PDF or photo, up to 5 MB</span></label>
        <div><label for="up-issuer-${id}">Garage name on the quotation</label><input id="up-issuer-${id}" value="${g ? esc(g.name) : ""}" maxlength="120"></div>
        <button class="btn" onclick="uploadLater('${id}')">Send the quotation</button>` : ""}
      <p class="err" id="need-err-${id}" role="alert"></p></section>`;
  }
  if (c.status === "CUSTOMER_CONFIRMATION_PENDING") return `<section class="need">
      <h3>This claim would cost you more than it pays</h3>
      <dl class="weigh"><div><dt>We would pay</dt><dd id="pay-inline-${id}">…</dd></div><div><dt>Your ${pol.ncb_percent}% no-claim bonus is worth</dt><dd>${inr(ncbAtStake(pol))}</dd></div></dl>
      <p>A paid claim resets the bonus at your next renewal. Many people pay for small repairs themselves.</p>
      <div class="need-btns"><button class="btn" onclick="customerDecision('${id}','withdraw')">I'll pay it myself</button>
        <button class="btn quiet" onclick="customerDecision('${id}','proceed')">Go ahead with the claim</button></div>
      <p class="err" id="need-err-${id}" role="alert"></p></section>`;
  return statusInfo(c.status, c).final || c.status === "SETTLED" ? "" : `<p class="got">${icon("check")}We don't need anything from you right now</p>`;
}

async function sendDocs(claimId) {
  const err = $(`need-err-${claimId}`);
  const docs = [...document.querySelectorAll(`.send-doc[data-claim="${claimId}"]:checked`)].map(x => x.value);
  if (!docs.length) { err.textContent = "Tick what you've sent us first."; return; }
  try {
    await api(`/claims/${claimId}/documents`, { documents: docs });
    toast("Thank you, we have them");
    refreshCar(claimId);
  } catch (e) { err.textContent = e.message; }
}

async function uploadLater(claimId) {
  const err = $(`need-err-${claimId}`);
  err.textContent = "";
  const file = $(`up-${claimId}`).files[0];
  const issuer = $(`up-issuer-${claimId}`).value.trim();
  const bad = !file ? "Choose the quotation first." : fileProblem(file) || (issuer.length < 3 ? "Type the garage's name as printed on the quotation." : "");
  if (bad) { err.textContent = bad; return; }
  try {
    await api(`/claims/${claimId}/quotation`, { filename: file.name, content_type: file.type, data_base64: await readFile(file), issuer });
    toast("Quotation received. Our surveyor prices it next");
    refreshCar(claimId);
  } catch (e) { err.textContent = e.message; }
}

async function fillPayout(c, pol) {
  if (awaitingPricing(c) || statusInfo(c.status, c).final) return;
  const box = $(`pay-${c.claim_id}`);
  try {
    const p = await api("/payout-preview", { policy_no: pol.policy_no, claim_id: c.claim_id, claim_type: c.claim_type, incident_date: c.incident_date, estimate: c.estimate });
    box.className = "";
    box.innerHTML = statement(p, { approved: c.approved_amount_inr, total: c.status === "SETTLED" ? "Paid" : c.approved_amount_inr ? paysWhom(c) : "Expected payout" });
    const inline = $(`pay-inline-${c.claim_id}`);
    if (inline) inline.textContent = inr(p.payable_inr);
  } catch { box.textContent = "We can't show it right now. Please try again in a moment."; }
}

async function customerDecision(claimId, decision) {
  if (decision === "withdraw" && !(await ask({ title: "Withdraw this claim?", text: "You pay for the repair yourself and your no-claim bonus stays as it is.", ok: "Withdraw it", cancel: "Not yet" }))) return;
  try {
    await api(`/claims/${claimId}/customer-decision`, { decision });
    toast(decision === "proceed" ? "Thank you, we'll go ahead" : "Claim withdrawn. Your no-claim bonus is safe");
    refreshCar(claimId);
  } catch (e) { $(`need-err-${claimId}`).textContent = e.message; }
}

// ---------- history ----------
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
  return cap(n.replace(/\b[A-Z][A-Z_]{1,}[A-Z]\b/g, code => (DOCS[code] ? DOCS[code].short : code)));
}

async function loadTimeline(claimId) {
  const box = $(`tl-${claimId}`);
  try {
    const { events } = await api(`/claims/${claimId}`);  // the API already leaves out our internal alerts and notes
    box.className = "";
    box.innerHTML = events.length ? `<ol class="timeline">${events.slice().reverse().map(e => {
      const what = e.action === "CREATED" ? "You filed the claim"
        : e.action === "REMINDER_SENT" ? "We sent you a reminder"
        : e.action === "NOTE" || !e.to_status ? `${who(e.actor)} added an update`
        : `${who(e.actor)}: ${statusInfo(e.to_status).label.toLowerCase()}`;
      const note = friendlyNote(e);
      return `<li><b>${esc(what)}</b>${note ? `<p>${esc(note)}</p>` : ""}<time>${niceTs(e.at)}</time></li>`;
    }).join("")}</ol>` : "No updates yet.";
  } catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}

// ---------- start ----------
$("description").addEventListener("input", () => { $("desc-count").textContent = `${$("description").value.length} of 500`; });
$("incident-date").addEventListener("change", () => { renderCoverNote(); renderSum(); });

resetFileForm();
showNeeds("accident");
renderWear();
route();
loadSamples();
watchBackend(loadSamples);
