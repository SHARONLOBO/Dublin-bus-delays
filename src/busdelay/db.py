"""Database connection and schema setup.  Run: python -m busdelay.db"""
import logging
import os
import time
from importlib.resources import files

import psycopg
from psycopg import sql

from .config import Settings

log = logging.getLogger("busdelay.db")


def setup_logging():
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def connect(settings=None, attempts=1, **kwargs):
    settings = settings or Settings()
    for attempt in range(1, attempts + 1):
        try:
            return psycopg.connect(settings.dsn, connect_timeout=10, **kwargs)
        except psycopg.OperationalError as error:
            if attempt == attempts:
                raise
            reason = str(error).strip().splitlines()[-1]
            log.warning("Database not ready (attempt %d/%d): %s", attempt, attempts, reason)
            time.sleep(3)


def migrate(conn):
    """Create all tables, then let the dashboard's read-only role see them."""
    with conn.transaction():
        conn.execute("select pg_advisory_xact_lock(7341)")
        conn.execute(files("busdelay").joinpath("schema.sql").read_text())
        role = os.environ.get("DASHBOARD_DB_USER", "dashboard_ro")
        if conn.execute("select 1 from pg_roles where rolname = %s", (role,)).fetchone():
            for schema in ("gtfs", "raw", "live", "ml", "ops", "analytics"):
                for statement in (
                    "grant usage on schema {s} to {r}",
                    "grant select on all tables in schema {s} to {r}",
                    "alter default privileges in schema {s} grant select on tables to {r}",
                ):
                    conn.execute(sql.SQL(statement).format(
                        s=sql.Identifier(schema), r=sql.Identifier(role)))


if __name__ == "__main__":
    setup_logging()
    with connect(attempts=20) as connection:
        migrate(connection)
    log.info("Schema is up to date")
