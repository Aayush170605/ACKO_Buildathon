/* ClaimDesk ops app: the overview, the queue and the activity list.
   claim.js has the page of one claim, copilot.js the copilot. The login and the calls to the API: shared/desk.js.
   Icons, windows and small helpers: shared/ui.js. */

// ---------- what a status means for us ----------
const REVIEW = ["NEW", "MANUAL_REVIEW", "SENIOR_REVIEW", "REJECT_RECOMMENDED"];  // with us, decide within 48 hours (S3)
const WAITING = ["DOCS_PENDING", "CUSTOMER_CONFIRMATION_PENDING"];               // with the customer
const APPROVED = ["FAST_TRACK_APPROVED", "APPROVED"];
const CLOSED = ["SETTLED", "REJECTED", "AUTO_CLOSED", "WITHDRAWN"];
const DECIDED = [...APPROVED, ...CLOSED];
const RISK_FLAGS = ["EARLY_CLAIM", "LATE_INTIMATION", "DUPLICATE_SUSPECTED"];
const REVIEW_HOURS = 48;      // S3: longer in review is a breach
const SOON_HOURS = 12;        // the time left turns red
const CLOSE_AFTER_DAYS = 15;  // S2: no documents, and the claim closes by itself
const STATUS = {
  NEW: "New", MANUAL_REVIEW: "Manual review", SENIOR_REVIEW: "Senior review", REJECT_RECOMMENDED: "Rejection advised",
  DOCS_PENDING: "Waiting for documents", CUSTOMER_CONFIRMATION_PENDING: "Waiting for an answer",
  FAST_TRACK_APPROVED: "Approved by the rules", APPROVED: "Approved", SETTLED: "Paid",
  REJECTED: "Rejected", AUTO_CLOSED: "Closed, no documents", WITHDRAWN: "Withdrawn",
};
/** A garage's quotation is waiting for its prices. */
const toPrice = c => REVIEW.includes(c.status) && c.status !== "REJECT_RECOMMENDED" && awaitingPricing(c);

// the lists in the menu
const VIEWS = {
  needs: { name: "Needs action", icon: "inbox", sub: "Claims that wait for a decision from us.", has: c => REVIEW.includes(c.status),
    empty: "Nothing is waiting for a decision. New claims show up here by themselves." },
  price: { name: "To price", icon: "receipt", sub: "Enter the prices from the garage's quotation. The rules then work out the payout.", has: toPrice,
    empty: "No quotations to price." },
  waiting: { name: "Waiting on customer", icon: "clock", sub: "We asked for documents or an answer. Reminders go out by themselves.", has: c => WAITING.includes(c.status),
    empty: "We aren't waiting for any customer." },
  approved: { name: "Approved", icon: "approved", sub: "The repair is under way. Mark a claim as paid once the bill is settled.", has: c => APPROVED.includes(c.status),
    empty: "No approved claims that still have to be paid." },
  closed: { name: "Closed", icon: "archive", sub: "Paid, rejected, withdrawn, or closed because the documents never came.", has: c => CLOSED.includes(c.status),
    empty: "No closed claims yet." },
  all: { name: "All claims", icon: "list", sub: "Every claim, whatever its status.", has: () => true, empty: "No claims yet." },
};

// What comes first. The first group that fits wins, see rankOf(). The last two only head the "All claims" list.
const RANKS = [
  ["Overdue", `In review for more than ${REVIEW_HOURS} hours.`],
  ["Due soon", `Less than ${SOON_HOURS} of the ${REVIEW_HOURS} hours left.`],
  ["High stakes", "Theft, a possible total loss, or more than ₹1,00,000. A senior decides."],
  ["Risk check", "The rules advise a rejection, or it was filed early, late or twice."],
  ["Ready to decide", "Nothing unusual. Price it or approve it."],
  ["Waiting on customer", "We need documents or an answer."],
  ["Approved", ""],
  ["Closed", ""],
];

let claims = [];
let loaded = false;   // the first answer has arrived
let view = "needs";   // the list that is open
let rank = 0;         // only this group, picked on the overview (0 = all)
let place = 0;        // where the open claim was in the list, so "Next claim" knows what follows
const canAct = () => role === "surveyor" || role === "ops_lead";
const claimLink = (id, tab = "") => `#claim/${encodeURIComponent(id)}${tab ? "/" + tab : ""}`;

// ---------- pages: every page has its own address, so Back works and a claim opens in a second tab ----------
function route() {
  if (!me) return;
  const [page, a = "", b = ""] = location.hash.slice(1).split("/").map(decodeURIComponent);
  const now = ["claims", "claim", "activity", "copilot", "admin"].includes(page) ? page : "overview";
  const sameClaim = now === "claim" && selected && selected.claim_id === a;
  ["overview", "claims", "claim", "activity", "copilot", "admin"].forEach(v => { $(`view-${v}`).hidden = v !== now; });
  if (now !== "claim") closeClaim();
  if (now === "claims") {
    if (a !== view) resetFilters();
    view = VIEWS[a] ? a : "needs";
    rank = Number(b) || 0;
  }
  document.title = `${{ overview: "Overview", claims: VIEWS[view].name, claim: a, activity: "Activity", copilot: "Copilot log", admin: "People and access" }[now]} | ClaimDesk Ops`;
  openMenu(false);
  renderNav();
  if (now === "overview") renderOverview();
  if (now === "claims") renderList();
  if (now === "claim") showClaim(a, b);
  if (now === "activity") loadActivity();
  if (now === "copilot") loadCopilotLog(Number(a) || 0);
  if (now === "admin") loadAdmin();
  if (!sameClaim) {
    window.scrollTo({ top: 0 });
    $("main").focus({ preventScroll: true });
    refresh();
  }
}

const onPage = v => !$(`view-${v}`).hidden;
function renderNav() {
  const here = location.hash.slice(1);
  const lists = Object.entries(VIEWS).map(([id, v]) => {
    const list = claims.filter(v.has), late = id === "needs" ? list.filter(c => rankOf(c) === 1).length : 0;
    return menuLink(`#claims/${id}`, v.name, v.icon, view === id && (onPage("claims") || onPage("claim")),
      `${late ? `<span class="tag-late">${late} late</span>` : ""}<span class="count">${list.length}</span>`);
  });
  draw($("nav"), menuLink("#overview", "Overview", "today", onPage("overview")) + "<hr>" + lists.join("") + "<hr>"
    + menuLink("#activity", "Activity", "activity", here.startsWith("activity"))
    + menuLink("#copilot", "Copilot log", "copilot", here.startsWith("copilot"))
    + (role === "ops_lead" ? menuLink("#admin", "Admin", "user", here.startsWith("admin")) : "")
    + (databasePage ? menuLink("/database", "Database", "database", false) : ""));
}

// ---------- under the name ----------
const accountMenu = () => (role === "ops_lead" ? `<button onclick="resetDb()">${icon("reset")}Reset the demo data</button>` : "");

async function resetDb() {
  const yes = await ask({ title: "Reset the demo data?", ok: "Reset everything", cancel: "Keep it",
    text: "Only the 13 claims of the data kit will be left. Every other claim is removed for good, also the ones customers filed." });
  if (!yes) return;
  try { await api("/admin/reset", {}); toast("The demo data is back to the start"); } catch (e) { toast(e.message, "alert"); }
  $("me").firstElementChild.open = false;
  location.hash = "#overview";
  refresh();
}

// ---------- time ----------
const hoursSince = ts => (Date.now() - new Date(ts.replace(" ", "T"))) / 36e5;
const daysBetween = (a, b) => Math.round((new Date(b.slice(0, 10)) - new Date(a.slice(0, 10))) / 864e5);
const span = h => (h < 1 ? "under 1 h" : h < 48 ? `${Math.floor(h)} h` : plural(Math.floor(h / 24), "day"));

/** Hours left on the clock that runs for this claim. Infinity when none does. */
function timeLeft(c) {
  if (REVIEW.includes(c.status)) return REVIEW_HOURS - hoursSince(c.status_updated_at);
  if (c.status === "DOCS_PENDING") return CLOSE_AFTER_DAYS * 24 - hoursSince(c.status_updated_at);
  return Infinity;
}

function due(c) {
  const left = timeLeft(c);
  if (REVIEW.includes(c.status)) {
    return left <= 0 ? `<span class="late">Overdue by ${span(-left)}</span>` : left <= SOON_HOURS ? `<span class="late">Due in ${span(left)}</span>` : `Due in ${span(left)}`;
  }
  if (c.status === "DOCS_PENDING") return `<span class="muted">${left > 0 ? `Closes in ${span(left)}` : "About to close"}</span>`;
  if (c.status === "CUSTOMER_CONFIRMATION_PENDING") return `<span class="muted">Asked ${span(hoursSince(c.status_updated_at))} ago</span>`;
  return `<span class="muted">${niceDate(c.status_updated_at)}</span>`;
}

// ---------- the ranking ----------
function rankOf(c) {
  if (CLOSED.includes(c.status)) return 8;
  if (APPROVED.includes(c.status)) return 7;
  if (WAITING.includes(c.status)) return 6;
  if (timeLeft(c) <= 0) return 1;
  if (timeLeft(c) <= SOON_HOURS) return 2;
  if (c.status === "SENIOR_REVIEW") return 3;
  if (c.status === "REJECT_RECOMMENDED" || RISK_FLAGS.some(f => c.flags.includes(f))) return 4;
  return 5;
}

const newest = (a, b) => b.status_updated_at.localeCompare(a.status_updated_at);
const ORDERS = {
  rank: (a, b) => rankOf(a) - rankOf(b) || timeLeft(a) - timeLeft(b) || b.payout_inr - a.payout_inr || newest(a, b),
  time: (a, b) => timeLeft(a) - timeLeft(b) || newest(a, b),
  payout: (a, b) => (b.payout_inr ?? -1) - (a.payout_inr ?? -1),
  newest: (a, b) => b.reported_at.localeCompare(a.reported_at),
};

// ---------- a claim in words ----------
/** The exclusion that applies (M-6), from what the customer declared. */
function exclusion(d) {
  if (d.driver_had_valid_licence === false) return "the driver had no valid licence";
  if (d.alcohol_involved) return "alcohol or drugs were involved";
  if (d.commercial_use) return "a private car was used for business";
  return { mechanical_breakdown: "it was a mechanical breakdown", electrical_breakdown: "it was an electrical breakdown", wear_tear: "it is wear and tear" }[d.cause] || "an exclusion applies";
}

/** Why the rules stopped a claim, in sentences. The flags come from the engine; with the policy they get more exact. */
function reasons(c, pol) {
  const twin = () => claims.find(x => x.policy_no === c.policy_no && x.claim_id !== c.claim_id && !["REJECTED", "AUTO_CLOSED"].includes(x.status)
    && Math.abs(daysBetween(x.incident_date, c.incident_date)) <= 3);
  const say = {
    POLICY_INACTIVE: () => "The policy wasn't active that day" + (pol ? `. It ran from ${niceDate(pol.start_date)} to ${niceDate(pol.end_date)}` : ""),
    EXCLUSION: () => `Not covered: ${exclusion(c.declarations)}`,
    EARLY_CLAIM: () => {
      if (!pol) return "It happened within 15 days of the policy's start";
      const days = daysBetween(pol.start_date, c.incident_date);
      return days < 0 ? `It happened ${plural(-days, "day")} before the policy started` : days ? `It happened ${plural(days, "day")} after the policy started` : "It happened on the day the policy started";
    },
    LATE_INTIMATION: () => `Reported ${plural(daysBetween(c.incident_date, c.reported_at), "day")} after it happened`,
    DUPLICATE_SUSPECTED: () => {
      const other = twin(), days = other ? Math.abs(daysBetween(other.incident_date, c.incident_date)) : 0;
      return other ? `${other.claim_id} on the same policy happened ${days ? `${plural(days, "day")} apart` : "on the same day"}` : "Another claim on this policy happened within 3 days";
    },
    TOTAL_LOSS_CANDIDATE: () => "The repair costs more than 75% of the car's value",
    HIGH_VALUE: () => "It pays more than ₹1,00,000",
    ZERO_DEP_EXHAUSTED: () => "Zero-dep is used up: 2 claims were approved this policy year",
    NCB_ADVISORY: () => "The no-claim bonus they'd lose is worth more than the payout",
  };
  const out = c.flags.filter(f => say[f]).map(f => say[f]());
  if (c.claim_type === "theft" && REVIEW.includes(c.status)) out.unshift("Every theft goes to a senior");
  if (/^R8/.test(c.engine_reason || "")) out.unshift(/(> |over )₹25,000/.test(c.engine_reason) ? "It pays more than ₹25,000, so a person decides" : "The garage isn't in our network, so a person decides");
  if (c.status === "FAST_TRACK_APPROVED") out.unshift("Up to ₹25,000 at a network garage, so the rules approved it");
  return out;
}

const toDo = c => (toPrice(c) ? "Price the quotation"
  : { NEW: "Approve or reject", MANUAL_REVIEW: "Approve or reject", SENIOR_REVIEW: "Senior decision", REJECT_RECOMMENDED: "Confirm the rejection" }[c.status] || STATUS[c.status]);

function whyText(c) {
  if (c.status === "DOCS_PENDING") {
    const missing = missingDocs(c).map(d => DOCS[d].short);
    return missing.length ? `Missing: ${andList(missing)}` : "We asked for more details";
  }
  if (CLOSED.includes(c.status) || c.status === "APPROVED") return "";
  const all = reasons(c);
  if (toPrice(c) && !all.length) return c.has_quotation ? "The garage's quotation is uploaded" : "The repair has no prices yet";
  return all.slice(0, 2).join(". ") || STATUS[c.status];
}

// ---------- the lists ----------
function claimRow(c) {
  const pay = c.payout_inr == null ? `<span class="muted">Not priced</span>` : CLOSED.includes(c.status) && c.status !== "SETTLED" ? `<span class="muted">–</span>` : inr(c.payout_inr);
  const why = whyText(c);
  return `<li><a class="row" href="${claimLink(c.claim_id)}">
    <span class="tile" title="${typeName(c.claim_type)}">${icon(c.claim_type)}</span>
    <span class="row-car"><b>${esc(c.holder_first_name)}'s ${esc(c.make_model)}</b><span>${typeName(c.claim_type)}, ${esc(c.claim_id)}</span></span>
    <span class="row-do"><b>${toDo(c)}</b>${why ? `<span>${esc(why)}</span>` : ""}</span>
    <span class="row-pay num">${pay}</span>
    <span class="row-due">${due(c)}</span></a></li>`;
}

/** The claims of the open list, filtered and in order. */
function listed() {
  const q = $("search").value.trim().toLowerCase(), kind = $("kind").value, state = $("state").value;
  const words = c => [c.claim_id, c.policy_no, c.holder_first_name, c.make_model, typeName(c.claim_type), STATUS[c.status]].join(" ").toLowerCase();
  return claims.filter(c => VIEWS[view].has(c) && (!rank || rankOf(c) === rank) && (!kind || c.claim_type === kind)
    && (!state || c.status === state) && (!q || words(c).includes(q))).sort(ORDERS[$("sort").value]);
}

/** Offer only what the list contains. The chosen option stays, even when nothing is left of it. */
function fillSelect(el, all, options) {
  const keep = el.value;
  el.innerHTML = `<option value="">${all}</option>` + options.map(([v, name]) => `<option value="${v}">${esc(name)}</option>`).join("");
  el.value = options.some(([v]) => v === keep) ? keep : "";
  el.hidden = options.length < 2;
}

function renderList() {
  const v = VIEWS[view], mine = claims.filter(v.has);
  $("list-title").textContent = v.name;
  $("list-sub").textContent = v.sub;
  if (!loaded) return;
  fillSelect($("kind"), "Every kind", Object.keys(CLAIM_TYPES).filter(t => mine.some(c => c.claim_type === t)).map(t => [t, typeName(t)]));
  fillSelect($("state"), "Every status", Object.keys(STATUS).filter(s => mine.some(c => c.status === s)).map(s => [s, STATUS[s]]));
  const rows = listed();
  if (!rows.length) {
    const filtered = rank || $("search").value || $("kind").value || $("state").value;
    draw($("list"), `<div class="empty">${tile(v.icon)}<b>${filtered ? "No claim matches this." : v.empty}</b>${filtered ? `<button class="btn quiet s" onclick="clearFilters()">Show all of them</button>` : ""}</div>`);
    return;
  }
  const grouped = $("sort").value === "rank" && ["needs", "price", "all"].includes(view);
  const groups = grouped ? RANKS.map((g, i) => [g, rows.filter(c => rankOf(c) === i + 1)]).filter(([, list]) => list.length) : [[["", ""], rows]];
  draw($("list"), `${rank ? `<p class="only">Only “${RANKS[rank - 1][0]}” is shown. <a class="link" href="#claims/${view}">Show all</a></p>` : ""}
    <div class="row cols" aria-hidden="true"><span></span><span>Claim</span><span>${["needs", "price"].includes(view) ? "Next step" : "Status"}</span><span>Payout</span><span>${["approved", "closed"].includes(view) ? "Since" : "Time left"}</span></div>
    ${groups.map(([[name, rule], list]) => `${name ? `<h2 class="group">${name} <span>${list.length}</span>${rule ? `<small>${rule}</small>` : ""}</h2>` : ""}<ul>${list.map(claimRow).join("")}</ul>`).join("")}`);
}

function resetFilters() { rank = 0; $("search").value = $("kind").value = $("state").value = ""; }

function clearFilters() {
  const grouped = rank;
  resetFilters();
  if (grouped) location.hash = `#claims/${view}`; else renderList();
}

// ---------- overview ----------
function renderOverview() {
  const hour = new Date().getHours();
  $("hello").textContent = `Good ${hour < 12 ? "morning" : hour < 17 ? "afternoon" : "evening"}, ${me}`;
  if (!loaded) return;
  view = "needs";   // "Next claim" goes through this list
  resetFilters();
  $("sort").value = "rank";
  const mine = listed(), late = mine.filter(c => rankOf(c) === 1).length;
  draw($("hello-text"), mine.length
    ? `${plural(mine.length, "claim needs", "claims need")} a decision.${late ? ` <span class="late">${plural(late, "is", "are")} past the ${REVIEW_HOURS} hours.</span>` : ` None is past the ${REVIEW_HOURS} hours.`}`
    : VIEWS.needs.empty);
  draw($("hello-go"), mine.length ? `<a class="btn" href="${claimLink(mine[0].claim_id)}">Open the most urgent claim${icon("right")}</a>` : "");
  draw($("up-next"), mine.length
    ? `<ul>${mine.slice(0, 5).map(claimRow).join("")}</ul>${mine.length > 5 ? `<a class="link more-link" href="#claims/needs">See all ${mine.length}</a>` : ""}`
    : `<div class="empty">${tile("approved")}<b>You're done for now.</b></div>`);
  const counts = RANKS.slice(0, 6).map((_, i) => claims.filter(c => rankOf(c) === i + 1).length), most = Math.max(...counts, 1);
  draw($("ranks"), RANKS.slice(0, 6).map(([name, rule], i) => `<li><a href="#claims/${i === 5 ? "waiting" : `needs/${i + 1}`}" class="${i === 0 ? "breach" : ""}">
    <span class="rank-name"><b>${name}</b><b class="num">${counts[i]}</b></span>
    <span class="rank-bar"><i style="width:${(counts[i] / most) * 100}%"></i></span><small>${rule}</small></a></li>`).join(""));
}

// ---------- history entries in words (also used on the claim page) ----------
const DID = {
  NEW: "opened it", MANUAL_REVIEW: "put it in manual review", SENIOR_REVIEW: "sent it to a senior", REJECT_RECOMMENDED: "advised a rejection",
  DOCS_PENDING: "asked for documents", CUSTOMER_CONFIRMATION_PENDING: "left the choice to the customer", FAST_TRACK_APPROVED: "approved it",
  APPROVED: "approved it", SETTLED: "marked it as paid", REJECTED: "rejected it", AUTO_CLOSED: "closed it, the documents never came", WITHDRAWN: "withdrew it",
};
const ACTORS = { engine: "The rules", sla: "The deadline check", copilot: "The copilot", seed: "Imported" };

/** [who, what they did, what they wrote]. Plain text, not escaped yet. */
function inWords(e, holder) {
  const who = e.actor.startsWith("ops:") ? e.actor.slice(4) : e.actor === "customer" ? holder : ACTORS[e.actor] || cap(e.actor);
  if (e.action === "CREATED") return [holder, "filed the claim", ""];
  if (e.action === "SLA_BREACH") return [who, `told the ops lead that the ${REVIEW_HOURS} hours are over`, ""];
  if (e.action === "REMINDER_SENT") return [who, `reminded ${holder}`, ""];
  if (e.actor === "seed" && e.to_status) return [who, `as “${STATUS[e.to_status]}”`, ""];
  if (!e.to_status) {
    // "Aayush priced the quotation: 3 line(s), gross ₹23,000 | comment", "Sent documents: PHOTOS", "Customer chose to go ahead…"
    const own = e.note.startsWith(who + " ") ? e.note.slice(who.length + 1) : e.actor === "customer" ? e.note.replace(/^Customer /, "") : "";
    if (!own) return [who, e.actor === "engine" ? "looked at it again" : "added a note", e.note];
    const [did, note = ""] = own.replace(/\b[A-Z_]{2,}\b/g, w => (DOCS[w] ? DOCS[w].short : w)).split(" | ");
    return [who, did[0].toLowerCase() + did.slice(1), note];
  }
  // the audit line of a decision starts with "Aayush - Claim Verified CL-0115, Decision made 1 | "; the rest is the comment
  const note = e.note.replace(/^.+ - Claim Verified [^|]*(\| )?/, "");
  return [who, DID[e.to_status] || `set it to ${e.to_status}`, note];
}

// ---------- activity ----------
let events = [];
async function loadActivity() {
  try { events = (await api("/events")).events; } catch (e) { draw($("events"), problem(e.message)); return; }
  const people = [...new Set(events.map(e => e.actor))].sort((a, b) => b.startsWith("ops:") - a.startsWith("ops:") || a.localeCompare(b));
  fillSelect($("who"), "Everyone", people.map(a => [a, a.startsWith("ops:") ? a.slice(4) : a === "customer" ? "Customers" : ACTORS[a] || cap(a)]));
  renderActivity();
}

function renderActivity() {
  const who = $("who").value;
  const days = {};
  events.filter(e => !who || e.actor === who).forEach(e => (days[e.at.slice(0, 10)] ??= []).push(e));
  draw($("events"), Object.entries(days).map(([day, list]) => `<h2 class="group">${niceDate(day)}</h2><ul>${list.map(e => {
    const [person, did, note] = inWords(e, e.holder_first_name);
    return `<li><a class="event" href="${claimLink(e.claim_id, "history")}"><time class="num">${e.at.slice(11, 16)}</time>
      <span><b>${esc(person)}</b> ${esc(did)}${note ? `<small>${esc(note)}</small>` : ""}</span>
      <span class="event-claim">${esc(e.claim_id)}<small>${esc(e.holder_first_name)}'s ${esc(e.make_model)}</small></span></a></li>`;
  }).join("")}</ul>`).join("") || `<div class="empty">${tile("activity")}<b>Nothing here yet.</b></div>`);
}

// ---------- data ----------
async function refresh() {
  if (!me) return;
  try {
    claims = (await api("/claims")).claims;
  } catch (e) {
    if (!loaded) draw($(onPage("claims") ? "list" : "hello-text"), onPage("claims") ? problem(e.message) : esc(e.message));
    return;
  }
  loaded = true;
  renderNav();
  if (onPage("overview")) renderOverview();
  if (onPage("claims")) renderList();
  if (onPage("claim")) renderClaimHead();
}

function start() {
  startDesk("With the account you got from your ops lead.");
  setInterval(() => document.visibilityState === "visible" && !$("login").open && refresh(), 30000);  // new claims show up by themselves
}
