"""Long-running poller.  Run: python -m busdelay.collector

This is a plain service rather than an Airflow task: it has to run every minute
without gaps, and a missed minute can never be collected again.
"""
import logging
import signal
import threading
from datetime import datetime, timezone

import psycopg
import requests

from . import gtfs_static
from .config import Settings
from .db import connect, migrate, setup_logging
from .feed import FeedError, fetch, parse
from .ingest import ingest, log_poll

log = logging.getLogger("busdelay.collector")
MAX_BACKOFF_S = 600


def next_delay(settings, failures, retry_after=None):
    """Seconds until the next call: the normal gap, doubling after each failure."""
    wait = settings.poll_seconds * 2 ** min(failures, 5)
    return min(max(wait, retry_after or 0), max(MAX_BACKOFF_S, retry_after or 0))


def ensure_timetable(conn, settings):
    if conn.execute("select 1 from gtfs.stop_times limit 1").fetchone() is None:
        log.info("No timetable yet; loading it (this takes a few minutes)")
        gtfs_static.refresh(conn, settings, force=True)
    conn.commit()


def still_connected(conn):
    if conn is None or conn.closed:
        return False
    try:
        conn.execute("select 1")
        conn.commit()
        return True
    except psycopg.Error:
        conn.close()
        return False


def run(settings, stop):
    session = requests.Session()
    failures, last_bucket, conn = 0, None, None
    while not stop.is_set():
        now = datetime.now(timezone.utc)
        retry_after = None
        try:
            # Checked before the call, so a database restart does not waste a poll.
            if not still_connected(conn):
                conn = connect(settings, attempts=20)
                migrate(conn)
                conn.commit()
                ensure_timetable(conn, settings)
                now = datetime.now(timezone.utc)
            feed = parse(fetch(settings.feed_url, settings.api_key, session), now)
            bucket = int(now.timestamp() // (settings.snapshot_minutes * 60))
            counts = ingest(conn, feed, now, take_snapshot=bucket != last_bucket)
            conn.commit()
            last_bucket, failures = bucket, 0
            log.info("trips=%(trips_total)d dublin=%(trips_dublin)d matched=%(trips_matched)d "
                     "running=%(trips_running)d stops=%(stops_written)d in %(duration_ms)dms", counts)
            if counts["trips_total"] > 50 and counts["trips_known_route"] < counts["trips_total"] / 2:
                log.warning("Most trips are not in the loaded timetable; it is probably out of date")
        except FeedError as error:
            failures += 1
            retry_after = error.retry_after
            log.error("Poll failed: %s", error)
            try:
                with conn.transaction(), conn.cursor() as cur:
                    log_poll(cur, now, ok=False, http_status=error.status, error=str(error))
                conn.commit()
            except psycopg.Error:
                conn = None
        except (psycopg.Error, requests.RequestException) as error:
            # Not the live feed's fault, so try again at the normal pace.
            log.error("Poll failed: %s: %s", type(error).__name__, str(error).strip())
            if conn is not None:
                conn.close()
            conn = None
        except Exception:
            failures += 1
            log.exception("Unexpected error; carrying on")
            if conn is not None:
                conn.close()
            conn = None
        elapsed = (datetime.now(timezone.utc) - now).total_seconds()
        # Never less than 60 s between calls, however long the work took.
        stop.wait(max(next_delay(settings, failures, retry_after) - elapsed, 1)
                  if elapsed < settings.poll_seconds else 1)
    if conn is not None:
        conn.close()
    log.info("Stopped")


if __name__ == "__main__":
    setup_logging()
    config = Settings()
    if not config.api_key:
        raise SystemExit("NTA_API_KEY is empty. Add your key to .env (see docs/DEPLOYMENT.md).")
    stopper = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stopper.set())
    run(config, stopper)
