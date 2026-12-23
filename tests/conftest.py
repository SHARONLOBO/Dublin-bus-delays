import os

import psycopg
import pytest

from busdelay.config import Settings
from busdelay.db import connect, migrate


@pytest.fixture
def conn(monkeypatch):
    """A fresh, empty database. Skipped if Postgres is not reachable."""
    base = Settings()
    try:
        admin = psycopg.connect(base.dsn, autocommit=True, connect_timeout=3)
    except psycopg.OperationalError:
        if os.environ.get("CI"):
            raise
        pytest.skip("Postgres is not running")
    admin.execute("drop database if exists busdelay_test with (force)")
    admin.execute("create database busdelay_test")
    monkeypatch.setenv("DB_NAME", "busdelay_test")
    connection = connect()
    migrate(connection)
    connection.commit()
    yield connection
    connection.close()
    admin.execute("drop database busdelay_test with (force)")
    admin.close()
