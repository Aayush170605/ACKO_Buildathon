/* ClaimDesk: what the ops app and the database page share besides their looks.
   Who is logged in, calls to the API with that login, and the menu on the left.
   The page itself brings route(), which shows what the address asks for, and accountMenu(), its own entries under the name. */

const TOKEN_KEY = "claimdesk_token";   // for this browser tab only; it ends after 30 minutes
let token = sessionStorage.getItem(TOKEN_KEY);
let me = "", role = "";                // from /api/auth/me
let databasePage = false;              // only for the ops lead, and only in development
const ROLES = { viewer: "Can look, not decide", surveyor: "Car surveyor", ops_lead: "Ops lead (admin)" };

// ---------- talking to the API ----------
/** fetch with the login. When the session has ended, the login window opens over the page. */
async function call(path, options = {}) {
  let r;
  try {
    r = await fetch("/api" + path, { ...options, headers: { ...options.headers, Authorization: `Bearer ${token}` } });
  } catch {
    throw new Error("ClaimDesk can't reach its backend right now.");
  }
  if (r.status === 401) askLogin("Your session has ended. Log in again and carry on: what you typed is still here.");
  return r;
}

async function api(path, body) {
  const r = await call(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "That didn't work. Check what you entered.");
  return data;
}

/** Replace what an element shows, only when it changed, and keep the keyboard focus on the same link. */
function draw(el, html) {
  if (el.drawn === html) return;
  const at = el.contains(document.activeElement) ? document.activeElement.getAttribute("href") : null;
  el.innerHTML = el.drawn = html;
  if (at) el.querySelector(`a[href="${CSS.escape(at)}"]`)?.focus();
}

const problem = text => `<div class="empty">${tile("alert")}<b>${esc(text)}</b><button class="btn quiet s" onclick="route()">Try again</button></div>`;

// ---------- the menu ----------
function openMenu(yes) { document.body.classList.toggle("menu-open", yes); }
const menuLink = (href, name, iconName, on, count = "") => `<a href="${href}" ${on ? 'aria-current="page"' : ""}>${icon(iconName)}<span>${name}</span>${count}</a>`;

// ---------- login ----------
// The name and the role come from the API. The buttons follow the role, and the API checks it again on every call.
function askLogin(note) {
  if ($("login").open) return;
  $("login").classList.toggle("first", !me);
  $("login-note").textContent = note;
  $("login-err").textContent = "";
  $("login").showModal();
}

async function login(ev) {
  ev.preventDefault();
  $("login-err").textContent = "";
  $("login-btn").disabled = true;
  try {
    const r = await fetch("/api/auth/login", {
      method: "POST", body: new URLSearchParams({ username: $("login-user").value.trim(), password: $("login-pass").value }),
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "We couldn't log you in. Please try again.");
    token = data.access_token;
    sessionStorage.setItem(TOKEN_KEY, token);
    $("login-pass").value = "";
    const before = me;
    await loadMe();
    $("login").close();
    if (before && before !== me) return location.reload();  // someone else now: drop what the last person typed
    route();
  } catch (e) {
    $("login-err").textContent = e instanceof TypeError ? "ClaimDesk can't reach its backend right now." : e.message;
  } finally { $("login-btn").disabled = false; }
}

function logout() {
  sessionStorage.removeItem(TOKEN_KEY);
  location.reload();
}

async function loadMe() {
  const u = await api("/auth/me");
  me = u.name;
  role = u.role;
  databasePage = u.database_page;
  $("me").innerHTML = `<details class="me"><summary><span class="avatar">${esc(me[0])}</span><span><b>${esc(me)}</b><small>${ROLES[role]}</small></span>${icon("up")}</summary>
    <div class="me-menu">${accountMenu()}<button onclick="logout()">${icon("logout")}Log out</button></div></details>`;
}

// ---------- start ----------
function startDesk(note) {
  $("login").addEventListener("cancel", e => e.preventDefault());  // Escape can't skip the login
  window.addEventListener("hashchange", route);
  document.addEventListener("click", e => { const m = $("me").firstElementChild; if (m && !m.contains(e.target)) m.open = false; });
  watchBackend(() => (me ? route() : token && loadMe().then(route).catch(() => {})));
  if (token) loadMe().then(route).catch(e => toast(e.message, "alert"));
  else askLogin(note);
}
