"""Every setting the backend reads, in one place. Nothing else touches os.environ.

Order: a real environment variable, then .env, then the default below. An empty value counts as
"not set", so GROQ_BASE_URL= falls back to the default instead of becoming an empty address.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.engine import URL, make_url

ROOT = Path(__file__).resolve().parent.parent
MIN_SECRET_LENGTH = 32


class SettingsError(RuntimeError):
    """A setting is missing or unsafe. The app refuses to start instead of running half-configured."""


def read_env_file(path: Path) -> dict[str, str]:
    """KEY=value lines. Comments need their own line."""
    if not path.exists():
        return {}
    out = {}
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            out[key.strip()] = value.strip().strip('"').strip("'")
    return out


@dataclass(frozen=True)
class Settings:
    app_env: str
    database_url: URL
    test_database_url: URL
    db_pool_size: int
    db_max_overflow: int
    jwt_secret: str = field(repr=False)
    auth_enforce: bool
    seed_user_password: str = field(repr=False)
    sla_scheduler: bool
    groq_api_key: str = field(repr=False)
    groq_model: str
    groq_base_url: str
    copilot_max_steps: int
    poll_interval: float
    job_visibility_timeout: int
    smtp_host: str
    smtp_port: int
    allow_external_smtp: bool

    @property
    def is_dev(self) -> bool:
        return self.app_env == "dev"

    @property
    def is_dev_or_test(self) -> bool:
        return self.app_env in ("dev", "test")

    @property
    def database_label(self) -> str:
        """Where the data lives, safe to show: never the user or the password."""
        u = self.database_url
        return f"postgresql://{u.host}:{u.port or 5432}/{u.database}"

    def check_api(self) -> None:
        """Called once when the API starts."""
        if len(self.jwt_secret.encode()) < MIN_SECRET_LENGTH:
            raise SettingsError(
                f"JWT_SECRET is missing or shorter than {MIN_SECRET_LENGTH} characters. Run ./start.sh, or put one in .env: "
                'python3 -c "import secrets; print(secrets.token_urlsafe(48))"'
            )
        if not self.auth_enforce and not self.is_dev_or_test:
            raise SettingsError("AUTH_ENFORCE=false is only allowed when APP_ENV is dev or test.")


def load(env: Mapping[str, str] | None = None, env_file: Path | None = None) -> Settings:
    values = {**read_env_file(env_file or ROOT / ".env"), **(os.environ if env is None else env)}

    def get(name: str, default: str = "") -> str:
        return values.get(name, "").strip() or default

    def number(name: str, default: int) -> int:
        try:
            return int(get(name, str(default)))
        except ValueError:
            raise SettingsError(f"{name} must be a whole number.") from None

    def decimal(name: str, default: float) -> float:
        try:
            return float(get(name, str(default)))
        except ValueError:
            raise SettingsError(f"{name} must be a number of seconds.") from None

    def switch(name: str, default: str) -> bool:
        return get(name, default).lower() not in ("off", "false", "0", "no")

    def database(name: str, fallback_db: str) -> URL:
        if get(name):
            return make_url(get(name))
        return URL.create(
            "postgresql+psycopg",
            username=get("POSTGRES_USER", "claimdesk"),
            password=get("POSTGRES_PASSWORD", "claimdesk-dev"),
            host=get("POSTGRES_HOST", "127.0.0.1"),
            port=number("POSTGRES_PORT", 5433),
            database=fallback_db,
        )

    app_env = get("APP_ENV", "prod").lower()  # nothing set = the strictest mode
    if app_env not in ("dev", "test", "prod"):
        raise SettingsError("APP_ENV must be dev, test or prod.")
    return Settings(
        app_env=app_env,
        database_url=database("DATABASE_URL", get("POSTGRES_DB", "claimdesk")),
        test_database_url=database("TEST_DATABASE_URL", "claimdesk_test"),
        db_pool_size=number("DB_POOL_SIZE", 5),
        db_max_overflow=number("DB_MAX_OVERFLOW", 5),
        jwt_secret=get("JWT_SECRET"),
        auth_enforce=switch("AUTH_ENFORCE", "true"),
        seed_user_password=get("SEED_USER_PASSWORD"),
        sla_scheduler=switch("CLAIMDESK_SLA_SCHEDULER", "on"),
        groq_api_key=get("GROQ_API_KEY"),
        groq_model=get("GROQ_MODEL", "openai/gpt-oss-120b"),
        groq_base_url=get("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
        copilot_max_steps=number("COPILOT_MAX_STEPS", 12),
        poll_interval=decimal("POLL_INTERVAL", 1.0),
        job_visibility_timeout=number("JOB_VISIBILITY_TIMEOUT", 600),
        smtp_host=get("SMTP_HOST", "localhost"),
        smtp_port=number("SMTP_PORT", 1025),
        allow_external_smtp=get("ALLOW_EXTERNAL_SMTP", "false").lower() in ("true", "1", "yes", "on"),
    )


settings = load()
