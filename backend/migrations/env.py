"""Connects Alembic to ClaimDesk's models and to the database in the settings."""

from logging.config import fileConfig

from alembic import context

from backend import models

if context.config.config_file_name:
    fileConfig(context.config.config_file_name, disable_existing_loggers=False)

if context.is_offline_mode():
    raise SystemExit("Offline mode isn't set up. Run the migration against a database.")

with models.engine.connect() as connection:
    context.configure(connection=connection, target_metadata=models.Base.metadata, compare_type=True, compare_server_default=True)
    with context.begin_transaction():
        context.run_migrations()
