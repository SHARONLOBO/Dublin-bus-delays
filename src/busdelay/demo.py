"""Build a complete demo in its own database.  Run: python -m busdelay.demo

Simulated history -> dbt -> training -> six more hours with live predictions,
so every dashboard page has something to show. Never touches the real database.
"""
import argparse
import logging
import os
import subprocess
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import psycopg
from psycopg import sql

from . import score, train
from .config import Settings
from .db import connect, migrate, setup_logging
from .simulate import history

log = logging.getLogger("busdelay.demo")


def dbt_build():
    folder = os.environ.get("DBT_DIR", "dbt")
    log.info("Building dbt models and running their tests")
    subprocess.run([os.environ.get("DBT_BIN", "dbt"), "build", "--quiet", "--project-dir", folder,
                    "--profiles-dir", folder, "--target-path", "/tmp/dbt-target",
                    "--log-path", "/tmp/dbt-logs"], check=True)


def main():
    setup_logging()
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=10)
    days = parser.parse_args().days

    real = Settings()
    name = "busdelay_demo"
    with psycopg.connect(replace(real, db_name="postgres").dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("drop database if exists {} with (force)").format(sql.Identifier(name)))
        admin.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
    os.environ["DB_NAME"] = name       # inherited by dbt and by every new Settings()

    end = datetime.now(timezone.utc)
    train_at, state = end - timedelta(hours=6), {"trained": False, "polls": 0}
    quiet = logging.getLogger("busdelay.score")

    def after_poll(now):
        if now < train_at:
            return
        if not state["trained"]:
            state["trained"] = True
            dbt_build()
            train.main()
            quiet.setLevel(logging.WARNING)
        if state["polls"] % 5 == 0:
            score.main(max_age_minutes=None)
        state["polls"] += 1

    with connect() as conn:
        migrate(conn)
        conn.commit()
        history(conn, Settings(), days, end=end, after_poll=after_poll)
    score.main(max_age_minutes=None)
    dbt_build()
    log.info("Demo ready. Open the demo dashboard on port 8502.")


if __name__ == "__main__":
    main()
