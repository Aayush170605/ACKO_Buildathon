"""backend/settings.py: where values come from, and when the app refuses to start."""

import pytest

from backend.settings import SettingsError, load, read_env_file

SECRET = "s" * 32


def make(tmp_path, env=None, file=""):
    path = tmp_path / ".env"
    path.write_text(file)
    return load(env or {}, path)


def test_an_empty_groq_url_falls_back_to_the_default(tmp_path):
    assert make(tmp_path, file="GROQ_BASE_URL=\n").groq_base_url == "https://api.groq.com/openai/v1"


def test_a_real_variable_wins_over_the_file(tmp_path):
    assert make(tmp_path, {"GROQ_MODEL": "from-env"}, "GROQ_MODEL=from-file").groq_model == "from-env"
    assert make(tmp_path, {}, "GROQ_MODEL=from-file").groq_model == "from-file"


def test_an_empty_real_variable_switches_the_key_off(tmp_path):
    assert make(tmp_path, {"GROQ_API_KEY": ""}, "GROQ_API_KEY=abc").groq_api_key == ""


def test_env_file_ignores_comments_and_quotes(tmp_path):
    path = tmp_path / ".env"
    path.write_text('# a comment\n\nA="one"\nB=two\nnot a setting\n')
    assert read_env_file(path) == {"A": "one", "B": "two"}
    assert read_env_file(tmp_path / "missing") == {}


def test_the_database_address_is_built_from_its_parts(tmp_path):
    s = make(tmp_path, {"POSTGRES_PASSWORD": "p@ss/word", "POSTGRES_HOST": "db", "POSTGRES_PORT": "5432"})
    assert s.database_url.password == "p@ss/word"
    assert s.database_label == "postgresql://db:5432/claimdesk"
    assert s.test_database_url.database == "claimdesk_test"


def test_database_url_wins_over_the_parts(tmp_path):
    s = make(tmp_path, {"DATABASE_URL": "postgresql+psycopg://u:secret@host/mine"})
    assert s.database_label == "postgresql://host:5432/mine"


def test_secrets_are_not_in_the_printed_settings(tmp_path):
    s = make(tmp_path, {"JWT_SECRET": SECRET, "GROQ_API_KEY": "gsk-private", "SEED_USER_PASSWORD": "hunter2", "POSTGRES_PASSWORD": "db-pass"})
    for secret in (SECRET, "gsk-private", "hunter2", "db-pass"):
        assert secret not in repr(s)


@pytest.mark.parametrize("secret", ["", "too-short"])
def test_the_api_needs_a_long_jwt_secret(tmp_path, secret):
    with pytest.raises(SettingsError, match="JWT_SECRET"):
        make(tmp_path, {"JWT_SECRET": secret, "APP_ENV": "dev"}).check_api()


def test_login_can_only_be_switched_off_in_dev_and_test(tmp_path):
    off = {"JWT_SECRET": SECRET, "AUTH_ENFORCE": "false"}
    make(tmp_path, {**off, "APP_ENV": "dev"}).check_api()
    make(tmp_path, {**off, "APP_ENV": "test"}).check_api()
    for env in ({"APP_ENV": "prod"}, {}):  # nothing set means prod
        with pytest.raises(SettingsError, match="AUTH_ENFORCE"):
            make(tmp_path, {**off, **env}).check_api()


def test_bad_values_are_named(tmp_path):
    with pytest.raises(SettingsError, match="DB_POOL_SIZE"):
        make(tmp_path, {"DB_POOL_SIZE": "many"})
    with pytest.raises(SettingsError, match="APP_ENV"):
        make(tmp_path, {"APP_ENV": "staging"})
