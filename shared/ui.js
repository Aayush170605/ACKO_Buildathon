/* ClaimDesk: what the customer app, the ops app and the database page have in common.
   Icons, small helpers, our own question windows and messages, and the "backend is down" banner. */
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const cap = s => (s ? s[0].toUpperCase() + s.slice(1) : s);
const inr = n => (n == null ? "–" : "₹" + Math.round(n).toLocaleString("en-IN"));
const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
const andList = a => (a.length < 2 ? a.join("") : `${a.slice(0, -1).join(", ")} and ${a[a.length - 1]}`);

// ---------- repeat-safe changes (Idempotency-Key) ----------
// One key per action. Sending the very same action again (a retry after a lost answer, a second click)
// reuses its key, so the server does it once. Changed details make a new key: it's a new request.
/** A random id. crypto.randomUUID needs https or localhost; a page opened by its address on the Wi-Fi has neither. */
function newKey() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40; b[8] = (b[8] & 0x3f) | 0x80;
  const h = [...b].map(x => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}
const actionKeys = {};
function keyFor(action, body) {
  const text = JSON.stringify(body), was = actionKeys[action];
  if (was && was.text === text) return was.key;
  return (actionKeys[action] = { text, key: newKey() }).key;
}
function keyDone(action) { delete actionKeys[action]; }

// ---------- dates: "18 Nov 2026" and "16 Dec, 23:08" ----------
const niceDate = iso => new Date(iso.slice(0, 10) + "T00:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
function niceTs(ts) {
  const d = new Date(ts.replace(" ", "T"));
  const day = d.toLocaleDateString("en-GB", { day: "numeric", month: "short", ...(d.getFullYear() === new Date().getFullYear() ? {} : { year: "numeric" }) });
  return `${day}, ${d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}`;
}

// ---------- icons (24 × 24, drawn with strokes in the text colour) ----------
const ICONS = {
  right: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  left: '<path d="M19 12H5M11 6l-6 6 6 6"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  up: '<path d="m6 15 6-6 6 6"/>',
  next: '<path d="m9 6 6 6-6 6"/>',
  check: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  more: '<circle cx="5.5" cy="12" r=".9"/><circle cx="12" cy="12" r=".9"/><circle cx="18.5" cy="12" r=".9"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4 4"/>',
  info: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5M12 8v.01"/>',
  alert: '<path d="M12 4.5 2.9 19.5h18.2z"/><path d="M12 10v4.5M12 17v.01"/>',
  clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
  upload: '<path d="M12 15V4.5M7.5 9 12 4.5 16.5 9M4.5 15.5v3a1.5 1.5 0 0 0 1.5 1.5h12a1.5 1.5 0 0 0 1.5-1.5v-3"/>',
  open: '<path d="M14 4.5h5.5V10M19 5l-8 8M17 14v4a1.5 1.5 0 0 1-1.5 1.5h-9.5A1.5 1.5 0 0 1 4.5 18V8.5A1.5 1.5 0 0 1 6 7h4"/>',
  edit: '<path d="M4.5 19.5l1-4L16 5l3 3L8.5 18.5z"/><path d="m13.5 7.5 3 3"/>',
  trash: '<path d="M4.5 7h15M9.5 7V4.5h5V7M6.5 7l.8 12.5h9.4L17.5 7M10 10.5v5.5M14 10.5v5.5"/>',
  lock: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  logout: '<path d="M10 4.5H6A1.5 1.5 0 0 0 4.5 6v12A1.5 1.5 0 0 0 6 19.5h4M10 12h10M16 8l4 4-4 4"/>',
  reset: '<path d="M4.5 5v5h5M4.9 10A7.8 7.8 0 1 1 4.2 13.5"/>',
  user: '<circle cx="12" cy="8" r="3.8"/><path d="M4.8 20c.6-4 3.5-6 7.2-6s6.6 2 7.2 6"/>',
  // what happened
  accident: '<path d="M3.5 16.5v-3.3c0-1 .7-1.8 1.7-2l2-.4 2.3-3.4A2 2 0 0 1 11.2 6.5h3.6a2 2 0 0 1 1.7.9l2.2 3.4.6.2c.9.3 1.5 1.1 1.5 2v3.5h-1.7M14.9 16.5H9.1M3.5 16.5h1.3"/><circle cx="7" cy="16.7" r="2"/><circle cx="17" cy="16.7" r="2"/><path d="M7.5 10.8h11"/>',
  car: '<path d="M3.5 16.5v-3.3c0-1 .7-1.8 1.7-2l2-.4 2.3-3.4A2 2 0 0 1 11.2 6.5h3.6a2 2 0 0 1 1.7.9l2.2 3.4.6.2c.9.3 1.5 1.1 1.5 2v3.5h-1.7M14.9 16.5H9.1M3.5 16.5h1.3"/><circle cx="7" cy="16.7" r="2"/><circle cx="17" cy="16.7" r="2"/>',
  theft: '<circle cx="8" cy="15.5" r="4"/><path d="m11 12.5 8-8M16 7.5l2.7 2.7M13.7 9.8l1.9 1.9"/>',
  flood: '<path d="M7 11.5a3.7 3.7 0 0 1 .4-7.3 5 5 0 0 1 9.3 1.5 3 3 0 0 1 .3 5.8M3.5 16c1.4 0 1.4 1 2.8 1s1.5-1 2.9-1 1.4 1 2.8 1 1.4-1 2.8-1 1.5 1 2.9 1 1.4-1 2.8-1M3.5 20c1.4 0 1.4 1 2.8 1s1.5-1 2.9-1 1.4 1 2.8 1 1.4-1 2.8-1 1.5 1 2.9 1 1.4-1 2.8-1"/>',
  glass: '<path d="M3.5 17.5 6.3 8a2 2 0 0 1 1.9-1.5h7.6A2 2 0 0 1 17.7 8l2.8 9.5z"/><path d="m12.5 6.5-1.8 4 2.6 1.5-1.8 5.5M13.3 12l3.7-1.5M10.7 10.5 8 11.7"/>',
  fire: '<path d="M12 3.5c.6 3.3 5.8 5.2 5.8 10.6a5.8 5.8 0 0 1-11.6 0c0-2.2 1-3.7 2.2-4.9.3 1.5.9 2.3 1.8 2.8C9.8 8.8 10.4 5.7 12 3.5z"/><path d="M12 19.9c-1.6 0-2.6-1.1-2.6-2.6S11 15 12 13.7c1 1.3 2.6 2.1 2.6 3.6S13.6 19.9 12 19.9z"/>',
  // documents
  rc: '<rect x="3.5" y="5.5" width="17" height="13" rx="2"/><path d="M3.5 9.5h17M7 13h4M7 15.5h7"/>',
  licence: '<rect x="3.5" y="5.5" width="17" height="13" rx="2"/><circle cx="8.7" cy="10.8" r="1.7"/><path d="M6 15.5c.3-1.4 1.3-2.2 2.7-2.2s2.4.8 2.7 2.2M14.5 10h3.5M14.5 13.5h3.5"/>',
  receipt: '<path d="M6 3.5h12v17l-2-1.4-2 1.4-2-1.4-2 1.4-2-1.4-2 1.4zM9.5 8h5M9.5 11.5h5"/>',
  camera: '<path d="M4.5 8h3l1.6-2.5h5.8L16.5 8h3A1.5 1.5 0 0 1 21 9.5v8a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 17.5v-8A1.5 1.5 0 0 1 4.5 8z"/><circle cx="12" cy="13" r="3.3"/>',
  police: '<path d="M12 3.5 5 6v5.5c0 4.3 2.8 7.3 7 9 4.2-1.7 7-4.7 7-9V6z"/><path d="M12 8.5l1 2.2 2.4.2-1.8 1.6.5 2.4-2.1-1.3-2.1 1.3.5-2.4-1.8-1.6 2.4-.2z"/>',
  keys: '<circle cx="7.5" cy="8" r="3.5"/><path d="M10.5 9.5 18 13l1.8-.8M15 11.6l-.9 2"/><circle cx="7.5" cy="16.5" r="3.5"/><path d="M11 16.5h8.5v2M16.5 16.5v1.7"/>',
  file: '<path d="M13.5 3.5H7A1.5 1.5 0 0 0 5.5 5v14A1.5 1.5 0 0 0 7 20.5h10a1.5 1.5 0 0 0 1.5-1.5V8.5zM13.5 3.5v5h5M9 13h6M9 16.5h4"/>',
  // places and people
  garage: '<path d="M14.8 5.2a4.4 4.4 0 0 0-5.6 5.6l-5 5a2 2 0 0 0 0 2.8l1.2 1.2a2 2 0 0 0 2.8 0l5-5a4.4 4.4 0 0 0 5.6-5.6L16 12l-3-1-1-3z"/>',
  phone: '<path d="M6 4h3l1.5 4-2 1.3a11 11 0 0 0 6.2 6.2l1.3-2 4 1.5v3A1.5 1.5 0 0 1 18.4 20C10.5 19.5 4.5 13.5 4 5.6A1.5 1.5 0 0 1 5.5 4z"/>',
  message: '<path d="M5.5 5h13A1.5 1.5 0 0 1 20 6.5v9a1.5 1.5 0 0 1-1.5 1.5H11l-4.5 3.5V17h-1A1.5 1.5 0 0 1 4 15.5v-9A1.5 1.5 0 0 1 5.5 5zM8 9.5h8M8 12.5h5"/>',
  // the ops app
  today: '<path d="M4 11.5 12 5l8 6.5M6 10v9h12v-9M10 19v-5h4v5"/>',
  inbox: '<path d="M4 13.5 6.2 6a1.5 1.5 0 0 1 1.4-1h8.8a1.5 1.5 0 0 1 1.4 1L20 13.5v4A1.5 1.5 0 0 1 18.5 19h-13A1.5 1.5 0 0 1 4 17.5zM4 13.5h4.5l1.2 2h4.6l1.2-2H20"/>',
  approved: '<circle cx="12" cy="12" r="8.5"/><path d="m8 12.3 2.8 2.7L16 9.5"/>',
  archive: '<rect x="3.5" y="5" width="17" height="4.5" rx="1"/><path d="M5 9.5V18a1.5 1.5 0 0 0 1.5 1.5h11A1.5 1.5 0 0 0 19 18V9.5M10 13h4"/>',
  list: '<path d="M8.5 7H20M8.5 12H20M8.5 17H20M4.5 7v.01M4.5 12v.01M4.5 17v.01"/>',
  activity: '<path d="M4.3 9.5A8.2 8.2 0 1 1 3.8 12M4 5v4.5h4.5M12 7.8V12l2.8 1.8"/>',
  copilot: '<path d="M11 4.5c.7 4 2.5 5.8 6.5 6.5-4 .7-5.8 2.5-6.5 6.5-.7-4-2.5-5.8-6.5-6.5 4-.7 5.8-2.5 6.5-6.5zM18 15.5c.3 1.7 1 2.4 2.7 2.7-1.7.3-2.4 1-2.7 2.7-.3-1.7-1-2.4-2.7-2.7 1.7-.3 2.4-1 2.7-2.7z"/>',
  database: '<ellipse cx="12" cy="6.5" rx="7.5" ry="3"/><path d="M4.5 6.5v11c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3v-11M4.5 12c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3"/>',
  table: '<rect x="3.5" y="5" width="17" height="14" rx="2"/><path d="M3.5 10h17M3.5 14.5h17M9.5 10v9"/>',
  terminal: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="m7.5 9.5 3 2.5-3 2.5M12.5 15h4"/>',
  rules: '<path d="M12 4.5v15M8 19.5h8M5 7.5c3 0 4-1 7-1s4 1 7 1M5 7.5l-2.5 6h5zM19 7.5l-2.5 6h5zM2.5 13.5a2.5 2 0 0 0 5 0M16.5 13.5a2.5 2 0 0 0 5 0"/>',
  sum: '<rect x="5" y="3.5" width="14" height="17" rx="2"/><path d="M8.5 7.5h7M8.5 12v.01M12 12v.01M15.5 12v.01M8.5 16v.01M12 16v.01M15.5 16v.01"/>',
  book: '<path d="M5.5 5A1.5 1.5 0 0 1 7 3.5h11.5v14H7A1.5 1.5 0 0 0 5.5 19zM5.5 19A1.5 1.5 0 0 0 7 20.5h11.5v-3"/>',
  think: '<circle cx="12" cy="12" r="8.5"/><path d="M8.5 12v.01M12 12v.01M15.5 12v.01"/>',
  shield: '<path d="M12 3.5 5 6v5.5c0 4.3 2.8 7.3 7 9 4.2-1.7 7-4.7 7-9V6z"/><path d="m9 11.8 2.2 2.2L15.3 10"/>',
  pause: '<path d="M9 7v10M15 7v10"/>',
};
const icon = (name, cls = "") => `<svg class="i ${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name] || ""}</svg>`;
const tile = name => `<span class="tile">${icon(name)}</span>`;
const LOGO = `<svg viewBox="0 0 32 32" aria-hidden="true"><rect class="logo-bg" width="32" height="32" rx="9" fill="var(--logo-bg, var(--primary))"/><g fill="none" stroke="var(--logo-ink, var(--white))" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M21.5 9.3a8.6 8.6 0 1 0 1.7 11.4"/><path d="m12.2 16 3.5 3.5 8.3-8.3"/></g></svg>`;
document.querySelectorAll("[data-i]").forEach(e => { e.innerHTML = e.dataset.i === "logo" ? LOGO : icon(e.dataset.i); });

/** A registration number, drawn as the plate on the car. */
const plate = reg => `<span class="plate"><i>IND</i><span>${esc(String(reg).replaceAll("-", " "))}</span></span>`;

// ---------- claims: the words and icons both apps use ----------
const CLAIM_TYPES = {
  accident: { name: "Accident", sub: "Hit something, or something hit you" },
  theft: { name: "Theft", sub: "The car was stolen" },
  flood: { name: "Flood or storm", sub: "Water or natural calamity damage" },
  glass: { name: "Broken glass", sub: "Windscreen, windows or mirrors" },
  fire: { name: "Fire", sub: "Damage from fire" },
};
const typeName = t => (CLAIM_TYPES[t] || { name: cap(t) }).name;
const DOCS = {
  RC: { name: "Registration certificate (RC)", short: "registration certificate", hint: "The car's ownership card", icon: "rc" },
  DRIVING_LICENCE: { name: "Driving licence", short: "driving licence", hint: "Of whoever was driving", icon: "licence" },
  REPAIR_ESTIMATE: { name: "Repair estimate", short: "repair estimate", hint: "The garage's quotation", icon: "receipt" },
  PHOTOS: { name: "Photos of the damage", short: "photos", hint: "2 to 4 clear photos from different sides", icon: "camera" },
  FIR: { name: "Police FIR", short: "police FIR", hint: "A copy of the police complaint", icon: "police" },
  BOTH_KEYS: { name: "Both car keys", short: "both car keys", hint: "You'll hand them over to us", icon: "keys" },
};
const docName = d => (DOCS[d] ? DOCS[d].name : d);
const DOCS_BY_TYPE = {
  accident: ["RC", "DRIVING_LICENCE", "REPAIR_ESTIMATE", "PHOTOS"],
  theft: ["RC", "DRIVING_LICENCE", "FIR", "BOTH_KEYS"],
  flood: ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
  glass: ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
  fire: ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
};
const missingDocs = c => (DOCS_BY_TYPE[c.claim_type] || []).filter(d => !c.documents_submitted.includes(d));
/** The surveyor still has to enter the garage's prices. */
const awaitingPricing = c => c.claim_type !== "theft" && !(c.estimate || []).length;

// ---------- messages and questions ----------
function toast(text, name = "check") {
  let t = $("toast");
  if (!t) {
    t = document.createElement("div");
    t.id = "toast";
    t.setAttribute("role", "status");
    document.body.append(t);
  }
  t.className = "toast";
  t.innerHTML = `${icon(name)}<span>${esc(text)}</span>`;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.add("hidden"), 3200);
}

/** Our own window instead of the browser's confirm() and prompt().
 *  Gives true or false. With a field: the text, or null when cancelled. */
function ask({ title, text = "", ok = "Yes", cancel = "Cancel", field = "" }) {
  return new Promise(resolve => {
    const d = document.createElement("dialog");
    d.className = "ask";
    d.innerHTML = `<form method="dialog"><h2>${esc(title)}</h2>${text ? `<p>${esc(text)}</p>` : ""}
      ${field ? `<label>${esc(field)}<textarea rows="3" maxlength="300"></textarea></label>` : ""}
      <div class="ask-btns"><button class="btn quiet" value="">${esc(cancel)}</button><button class="btn" value="ok">${esc(ok)}</button></div></form>`;
    document.body.append(d);
    d.addEventListener("close", () => {
      const yes = d.returnValue === "ok";
      resolve(field ? (yes ? d.querySelector("textarea").value.trim() : null) : yes);
      d.remove();
    });
    d.showModal();
  });
}

// ---------- is the backend there? ----------
/** Says so plainly when it isn't, instead of letting things fail one by one. Asks every 5 seconds. */
function watchBackend(onBack) {
  const bar = document.createElement("div");
  bar.className = "conn-bar hidden";
  bar.setAttribute("role", "alert");
  bar.innerHTML = `${icon("alert")}<span>ClaimDesk can't reach its backend, so nothing can be loaded or saved right now. Start it with <code>./start.sh</code></span>`;
  document.body.prepend(bar);
  const check = async () => {
    let ok = false;
    try { const r = await fetch("/api/health"); ok = r.ok && (await r.json()).ok === true; } catch { ok = false; }
    const wasDown = !bar.classList.contains("hidden");
    bar.classList.toggle("hidden", ok);
    if (ok && wasDown) onBack();
  };
  check();
  setInterval(check, 5000);
}
