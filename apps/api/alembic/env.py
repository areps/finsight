import os

from alembic import context
from sqlalchemy import create_engine

import finsight.models  # noqa: F401
from finsight.core.db import Base

target_metadata = Base.metadata


def _url() -> str:
    url = os.environ.get("FINSIGHT_MIGRATION_DATABASE_URL") or os.environ.get("FINSIGHT_DATABASE_URL")
    if not url:
        raise RuntimeError("Set FINSIGHT_MIGRATION_DATABASE_URL (owner role) to run migrations")
    return url


def run_migrations_online() -> None:
    engine = create_engine(_url())
    with engine.connect() as conn:
        context.configure(connection=conn, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
