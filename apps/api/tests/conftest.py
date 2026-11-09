import os
import subprocess
import sys
import tempfile
from datetime import date
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

HOST = os.environ.get("FINSIGHT_TEST_DB_HOST", "127.0.0.1")
PORT = os.environ.get("FINSIGHT_TEST_DB_PORT", "5433")
TEST_DB = os.environ.get("FINSIGHT_TEST_DB", "finsight_test")  # per-worktree name lets suites run in parallel
# RC1 data safety: the suite DROPs this database. Only a clearly disposable name is accepted — never the owner's.
if not __import__("re").fullmatch(r"finsight_[a-z0-9_]*(test|livecheck)[a-z0-9_]*", TEST_DB):
    raise SystemExit(f"Refusing to run tests against database '{TEST_DB}': name must look like finsight_*test*.")
OWNER = f"postgresql+psycopg://finsight_owner:finsight_owner_dev@{HOST}:{PORT}/{TEST_DB}"
APP = f"postgresql+psycopg://finsight_app:finsight_app_dev@{HOST}:{PORT}/{TEST_DB}"

os.environ.update(
    {
        "FINSIGHT_DATABASE_URL": APP,
        "FINSIGHT_MIGRATION_DATABASE_URL": OWNER,
        "FINSIGHT_SESSION_SECRET": "test-secret-" + "x" * 40,
        "FINSIGHT_PUBLIC_BASE_URL": "http://localhost:3000",
        "FINSIGHT_COOKIE_SECURE": "false",
        "FINSIGHT_DB_APP_PASSWORD": "finsight_app_dev",
        "FINSIGHT_UPLOAD_DIR": tempfile.mkdtemp(prefix="finsight-test-uploads-"),
        "FINSIGHT_AI_ENABLED": "false",
    }
)

import finsight.models  # noqa: E402,F401  every table registered, even when one test file runs alone

API_DIR = Path(__file__).resolve().parents[1]


def _owner_conn(db=TEST_DB):
    return psycopg.connect(
        host=HOST, port=PORT, user="finsight_owner", password="finsight_owner_dev", dbname=db, autocommit=True
    )


@pytest.fixture(scope="session", autouse=True)
def database():
    with _owner_conn("finsight") as c:
        c.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        c.execute(f"CREATE DATABASE {TEST_DB}")
    r = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=API_DIR,
        capture_output=True,
        text=True,
        env={**os.environ},
        check=False,
    )
    assert r.returncode == 0, r.stderr
    yield


TABLES_KEEP = {"alembic_version", "ledger_account", "institution"}


@pytest.fixture(autouse=True)
def clean(database):
    from finsight.core.db import reset_engine_for_tests

    with _owner_conn() as c:
        rows = c.execute("select tablename from pg_tables where schemaname='public'").fetchall()
        tables = [t for (t,) in rows if t not in TABLES_KEEP]
        c.execute("TRUNCATE " + ", ".join(tables) + " CASCADE")
        # remove per-account ledger leaves created by previous tests (keep the seeded chart)
        c.execute("ALTER TABLE ledger_account DISABLE TRIGGER USER")
        c.execute("DELETE FROM ledger_account WHERE is_system = false")
        c.execute("ALTER TABLE ledger_account ENABLE TRIGGER USER")
    reset_engine_for_tests()
    from finsight.core.db import session_factory
    from finsight.settings.service import seed_all

    db = session_factory()()
    seed_all(db)
    db.commit()
    db.close()
    yield


@pytest.fixture
def db():
    from finsight.core.db import session_factory

    s = session_factory()()
    yield s
    s.rollback()
    s.close()


def D(x) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"))


@pytest.fixture
def d():
    return D


@pytest.fixture
def day():
    return lambda m, dd, y=2026: date(y, m, dd)
