/* ClaimDesk ops app: the Admin page (localhost:3001/admin, or #admin). Who can log in and what each person may do.
   Only the ops lead sees it in the menu, and the API checks that again on every call (backend/admin_users.py).
   The same rules apply to the command python -m backend.users, for example: there is always one ops lead. */

const ROLE_PICK = [
  ["viewer", "View only", "Opens every claim and its history. Can't change anything."],
  ["surveyor", "Car surveyor", "Prices quotations, approves, rejects, asks for documents and uses the copilot."],
  ["ops_lead", "Admin", "Everything a surveyor does. Also manages people and the demo data."],
];
const ROLE_NAME = Object.fromEntries(ROLE_PICK.map(([id, name]) => [id, name]));
const USERNAME_RULE = /^[a-z][a-z0-9._-]{1,31}$/;
let people = { users: [], events: [] };
let editing = { mode: "add", user: null };  // what the window is for: add | role | password

async function loadAdmin() {
  const admin = role === "ops_lead";
  $("add-person").hidden = !admin;
  if (!admin) {
    $("people-log-box").hidden = true;
    draw($("people"), `<li class="empty">${tile("lock")}<b>Only an admin can manage people</b>You are logged in as ${esc(me)}. Ask your ops lead for a change.</li>`);
    return;
  }
  try { people = await api("/admin/users"); } catch (e) { draw($("people"), `<li>${problem(e.message)}</li>`); return; }
  renderPeople();
}

function renderPeople() {
  const { users, events } = people, on = users.filter(u => u.active).length;
  $("people-sub").textContent = `${plural(on, "person", "people")} can log in to ClaimDesk. A change counts at once: nobody has to log in again.`;
  draw($("people"), users.map(personRow).join(""));
  $("people-log-box").hidden = false;
  draw($("people-log"), events.length ? events.map(changeRow).join("") : `<li class="muted">No changes yet. When you add a person, it shows up here.</li>`);
}

function personRow(u) {
  const acts = [];
  if (!u.you) acts.push(["role", "Change what they may do"]);
  acts.push(["password", "Set a new password"]);
  if (!u.you) acts.push(u.active ? ["off", "Stop them logging in"] : ["on", "Let them log in again"], ["remove", "Remove"]);
  const about = (ROLE_PICK.find(r => r[0] === u.role) || [])[2] || "";
  return `<li class="person${u.active ? "" : " off"}">
    <span class="avatar" aria-hidden="true">${esc(u.name[0])}</span>
    <span class="person-who"><b>${esc(u.name)}${u.you ? ' <span class="chip">You</span>' : ""}</b><small>${esc(u.username)}</small></span>
    <span class="person-role"><b>${ROLE_NAME[u.role] || esc(u.role)}</b><small>${esc(about)}</small></span>
    <span class="person-state">${u.active ? `${icon("check")}Can log in` : `${icon("lock")}Switched off`}</span>
    <details class="row-menu"><summary class="btn quiet s" aria-label="Change ${esc(u.name)}">Change${icon("down")}</summary>
      <div>${acts.map(([a, text]) => `<button type="button" onclick="personAction('${a}', '${esc(u.username)}')">${text}</button>`).join("")}</div></details>
  </li>`;
}

function changeRow(e) {
  const who = e.actor === "terminal" ? "Someone in the terminal" : e.actor;
  return `<li><time class="num">${niceTs(e.at)}</time><span><b>${esc(who)}</b> ${esc(e.note)}</span></li>`;
}

// ---------- the window: add a person, change the role, set a password ----------
function openPerson(mode, user = null) {
  editing = { mode, user };
  const name = user ? esc(user.name) : "";
  $("person-title").textContent = { add: "Add person", role: `What may ${user?.name} do?`, password: `New password for ${user?.name}` }[mode];
  $("person-note").innerHTML = { add: "They can log in at once with this username and password.",
    role: `${name} doesn't have to log in again: the new role counts from their next click.`,
    password: `${name} logs in with it from now on. Tell them the new password yourself.` }[mode];
  document.querySelectorAll(".p-new").forEach(e => { e.hidden = mode !== "add"; });
  $("person").querySelector(".p-role").hidden = mode === "password";
  $("person").querySelector(".p-pass").hidden = mode === "role";
  $("p-save").textContent = { add: "Add person", role: "Save", password: "Save the password" }[mode];
  const current = user ? user.role : "surveyor";
  $("p-roles").innerHTML = ROLE_PICK.map(([id, title, text]) => `<label class="role-pick"><input type="radio" name="p-role" value="${id}" ${id === current ? "checked" : ""} />
    <span><b>${title}</b><small>${text}</small></span></label>`).join("");
  ["p-name", "p-user", "p-pass"].forEach(id => { $(id).value = ""; });
  delete $("p-user").dataset.typed;
  $("p-pass").type = "password";
  $("person").querySelector(".show-pass input").checked = false;
  $("p-err").textContent = "";
  $("person").showModal();
  (mode === "role" ? $("person").querySelector("input:checked") : $(mode === "add" ? "p-name" : "p-pass")).focus();
}

/** "Meera Shah" → "meera", until the username is typed by hand. */
function suggestUsername() {
  if ($("p-user").dataset.typed) return;
  $("p-user").value = ($("p-name").value.trim().toLowerCase().split(/\s+/)[0] || "").replace(/[^a-z0-9._-]/g, "").slice(0, 32);
}

function problemIn() {
  const { mode } = editing;
  if (mode === "add") {
    if (!$("p-name").value.trim()) return ["p-name", "Give their name, for example “Meera”."];
    if (!USERNAME_RULE.test($("p-user").value.trim().toLowerCase())) return ["p-user", "A username is 2 to 32 small letters or digits (dot, dash and underscore are fine), starting with a letter."];
  }
  if (mode !== "role" && !$("p-pass").value) return ["p-pass", "Choose a password for them."];
  return null;
}

async function savePerson(ev) {
  ev.preventDefault();
  const wrong = problemIn();
  if (wrong) { $("p-err").textContent = wrong[1]; $(wrong[0]).focus(); return; }
  const { mode, user } = editing, picked = $("person").querySelector("input[name=p-role]:checked").value;
  const body = mode === "add" ? { username: $("p-user").value.trim().toLowerCase(), name: $("p-name").value.trim(), role: picked, password: $("p-pass").value }
    : mode === "role" ? { role: picked } : { password: $("p-pass").value };
  $("p-save").disabled = true;
  $("p-err").textContent = "";
  try {
    people = await api(mode === "add" ? "/admin/users" : `/admin/users/${encodeURIComponent(user.username)}`, body);
    $("person").close();
    renderPeople();
    toast(mode === "add" ? `${body.name} can log in now, as ${ROLE_NAME[picked].toLowerCase()}`
      : mode === "role" ? `${user.name} is now ${ROLE_NAME[picked].toLowerCase()}` : `New password saved for ${user.name}`);
  } catch (e) {
    $("p-err").textContent = e.message;
  } finally { $("p-save").disabled = false; }
}

// ---------- the "Change" menu of a row ----------
async function personAction(action, username) {
  document.querySelectorAll(".row-menu[open]").forEach(d => { d.open = false; });
  const u = people.users.find(p => p.username === username);
  if (!u) return;
  if (action === "role" || action === "password") return openPerson(action, u);
  const url = `/admin/users/${encodeURIComponent(username)}`;
  let call, done;
  if (action === "off") {
    const yes = await ask({ title: `Stop ${u.name} logging in?`, ok: "Stop logging in", cancel: "Keep it",
      text: `${u.name} is logged out at once. Nothing they did is lost, and you can let them log in again later.` });
    if (!yes) return;
    [call, done] = [() => api(url, { active: false }), `${u.name} can't log in any more`];
  } else if (action === "on") {
    [call, done] = [() => api(url, { active: true }), `${u.name} can log in again`];
  } else {
    const yes = await ask({ title: `Remove ${u.name}?`, ok: "Remove", cancel: "Keep",
      text: `The login ${u.username} is deleted. Their name stays in the history of the claims they worked on.\nTo keep it for later, choose “Stop them logging in” instead.` });
    if (!yes) return;
    [call, done] = [() => api(`${url}/remove`, {}), `${u.name} is removed`];
  }
  try { people = await call(); renderPeople(); toast(done); } catch (e) { toast(e.message, "alert"); }
}

document.addEventListener("click", e => {
  document.querySelectorAll(".row-menu[open]").forEach(d => { if (!d.contains(e.target)) d.open = false; });
});
