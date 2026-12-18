"""Shared test set-up. The tests run on a real PostgreSQL database (claimdesk_test), because the
behaviour that matters here, such as foreign keys, sequences and locks, only exists there."""

import base64
import os
from collections.abc import Iterator
from types import SimpleNamespace

import pytest

# These have to be set before anything from backend is imported.
os.environ.update(
    APP_ENV="dev",
    AUTH_ENFORCE="true",
    CLAIMDESK_SLA_SCHEDULER="off",
    GROQ_API_KEY="",
    SEED_USER_PASSWORD="test-password",
    JWT_SECRET="only-for-tests-" + "x" * 64,
)

from backend import settings as settings_module  # noqa: E402

test_url = settings_module.settings.test_database_url
if not (test_url.database or "").endswith("_test"):
    raise SystemExit(f"Tests wipe their database, so its name must end in _test (got {test_url.database!r}).")
os.environ["DATABASE_URL"] = test_url.render_as_string(hide_password=False)
settings_module.settings = settings_module.load()

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from backend import auth, models, routes, seed  # noqa: E402
from backend.main import app  # noqa: E402

PASSWORD = "test-password"
SEED_HASH = auth.hasher.hash(PASSWORD)  # hashed once: argon2 is slow on purpose
ROLES = {"viewer": "avinash", "surveyor": "aarushi", "ops_lead": "aayush"}
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


class Api:
    """A logged-in client: api.get(path), api.post(path, body)."""

    def __init__(self, client: TestClient, token: str | None):
        self.client = client
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}

    def get(self, path: str):
        return self.client.get(path, headers=self.headers)

    def post(self, path: str, body: dict | None = None):
        return self.client.post(path, json=body or {}, headers=self.headers)


@pytest.fixture(scope="session")
def client() -> Iterator[TestClient]:
    """Build the schema from the migrations (down and up again, so both directions are tested)."""
    cfg = Config(str(settings_module.ROOT / "alembic.ini"))
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    seed.seed_if_empty()
    with TestClient(app) as c:
        yield c
    models.engine.dispose()


@pytest.fixture(autouse=True)
def fresh_data(client: TestClient) -> None:
    """Every test starts from the 13 claims of the data kit, no copilot runs, and only the seeded logins, all active."""
    seed.reset()
    with Session(models.engine) as s, s.begin():
        s.execute(text("TRUNCATE agent_runs, agent_steps, user_events, jobs, workers, idempotency_keys RESTART IDENTITY"))
        s.execute(text("DELETE FROM users WHERE NOT (username = ANY(:keep))"), {"keep": [u[0] for u in seed.STAFF]})
        seed.seed_users(s)  # back if a test removed one
        for username, _, role in seed.STAFF:  # and their own password, in case a test changed it
            s.execute(
                text("UPDATE users SET is_active = true, role = :r, password_hash = :h WHERE username = :u"),
                {"r": role, "u": username, "h": SEED_HASH},
            )


def customer_token(policy_no: str) -> str:
    """A login of the customer who owns this policy (MP-1001 → Arjun, CU-0001)."""
    with Session(models.engine) as s:
        customer_id = s.get_one(models.Policy, policy_no).customer_id
    assert customer_id
    return auth.make_token(customer_id, "customer")


@pytest.fixture
def filed_on_12_dec(monkeypatch: pytest.MonkeyPatch) -> None:
    """Claims filed without reported_at count as filed on 12 Dec 2026 at noon, the day the test dates were
    written for. Without it a test claim for 10 Dec is reported late (more than 7 days) from 18 Dec on and goes
    to manual review instead of the fast track."""
    monkeypatch.setattr(routes, "now_ist", lambda: "2026-12-12T12:00:00")


@pytest.fixture
def api(client: TestClient) -> SimpleNamespace:
    """One client per role: api.surveyor.post(...), api.customer("MP-1001").get(...) for the owner of that
    policy, api.nobody.get(...)."""
    staff = {role: Api(client, auth.make_token(username, role)) for role, username in ROLES.items()}
    return SimpleNamespace(**staff, nobody=Api(client, None), customer=lambda policy_no: Api(client, customer_token(policy_no)))


@pytest.fixture
def session() -> Iterator[Session]:
    with Session(models.engine) as s:
        yield s
