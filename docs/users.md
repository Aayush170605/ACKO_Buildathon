# Staff logins and roles

This page is about staff. Customers make their own account on the customer app (email and password, together with their first car's insurance) and are not managed here; the 12 sample customers come from `backend/data/customers.json` and come back on every reset.
Staff log in with a username and password, and their **role** decides what they may do.

## The three roles

| Role | Shown in the app as | May |
|---|---|---|
| `viewer` | View only | open every list and claim, read the history and the copilot log. Every button that changes something is locked, and the server answers 403 |
| `surveyor` | Car surveyor | everything a viewer can, plus price a quotation, approve, reject, ask for documents, add notes, run the copilot |
| `ops_lead` | Admin | everything a surveyor can, plus the Admin page, resetting the demo data, running the SLA job, filing a claim with a chosen number, and `/database` (in development only) |

Who may call which endpoint is listed in [rbac.md](rbac.md).

## The logins you get on a new database

| Username | Name in the app | Role |
|---|---|---|
| `aayush` | Aayush | Admin, car insurance |
| `aarushi` | Aarushi | Car surveyor |
| `avinash` | Avinash | View only: he works in life insurance, so he can look at car claims but not change them |

Their password is `SEED_USER_PASSWORD` in `.env` (`123` while developing).

## The Admin page (the easy way)

Open **http://localhost:3001/admin** and log in as `aayush`. The page is called **People and access**
and is also in the menu on the left as **Admin**. Only an admin sees it.

**Add a person**
1. Press **Add person**.
2. Type their name. A username is suggested from it; change it if you like.
3. Pick what they may do: **View only**, **Car surveyor** or **Admin**.
4. Choose a password, and tell it to them yourself.
5. Press **Add person**. They can log in straight away.

**Change or remove a person:** press **Change** on their row and pick one:
- **Change what they may do**: another role. It counts from their next click; they don't log in again.
- **Set a new password**
- **Stop them logging in**: they are logged out at once and can be let back in later (**Let them log in again**).
- **Remove**: deletes the login. Their name stays in the history of the claims they worked on.

Under **Recent changes** the page lists who added, changed or removed whom, and when.

Safety rules:
- On your own row you can only set a new password. Nobody can switch off, demote or remove themselves.
- There is always at least one admin.
- Passwords are stored only as an argon2 hash. A short one such as `123` is allowed only when `APP_ENV`
  is `dev` or `test`; anywhere else a password needs at least 8 characters. Before you open the apps
  to other devices (`WEB_BIND=0.0.0.0` in `.env`), give everyone a real password.

## The terminal (the backup)

If nobody can log in as an admin any more, the same changes work from the terminal while ClaimDesk
runs in Docker:

| What you want | Command |
|---|---|
| See every login | `docker compose exec api python -m backend.users list` |
| Add a person | `docker compose exec api python -m backend.users add meera "Meera" surveyor` |
| Give a login another role | `docker compose exec api python -m backend.users role meera ops_lead` |
| Set a new password | `docker compose exec api python -m backend.users password meera` |
| Stop a login / let it in again | `docker compose exec api python -m backend.users off meera` / `on meera` |
| Delete a login | `docker compose exec api python -m backend.users remove meera` |

`add` and `password` ask for the password twice without showing it. Without Docker, use
`./venv/bin/python -m backend.users …` from the project folder. Changes made here show up under
**Recent changes** as made "in the terminal".

## For developers

- The rules live in `backend/users.py` and are shared by the page (`backend/admin_users.py`,
  `/api/admin/users`) and the command, so both refuse the same things.
- The first three logins are created once, when ClaimDesk starts on an empty database (`STAFF` in
  `backend/seed.py`). Editing that list later doesn't change logins that already exist.
- A new kind of role (say, "claims manager") is a code change: `STAFF_ROLES` and the rules such as
  `Surveyor` in `backend/auth.py`, the table in `docs/rbac.md`, `ROLES` in `shared/desk.js`, `canAct` in
  `ops-app/app.js` and `ROLE_PICK` in `ops-app/admin.js`. `tests/test_rbac.py` fails until the table and
  the code agree.
