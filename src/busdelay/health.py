"""Hourly check that data is still arriving.  Run: python -m busdelay.health

Fails (exit 1) if polling has stopped, so the Airflow run turns red. If the
timetable has gone out of date, it is reloaded instead.
"""
import logging
import sys

from . import gtfs_static
from .config import Settings
from .db import connect, setup_logging

log = logging.getLogger("busdelay.health")


def main():
    settings = Settings()
    with connect(settings) as conn:
        age, = conn.execute("""select extract(epoch from now() - max(polled_at)) / 60
                               from raw.polls where ok""").fetchone()
        last_error = conn.execute("""select error from raw.polls where not ok
                                     order by polled_at desc limit 1""").fetchone()
        if age is None or age > 15:
            log.error("No successful poll in the last 15 minutes. Last error: %s. "
                      "See: docker compose logs collector", last_error[0] if last_error else "none")
            return 1
        total, known, dublin, matched = conn.execute("""
            select coalesce(sum(trips_total), 0), coalesce(sum(trips_known_route), 0),
                   coalesce(sum(trips_dublin), 0), coalesce(sum(trips_matched), 0)
            from raw.polls where ok and polled_at > now() - interval '30 minutes'""").fetchone()
        conn.commit()
        log.info("Last poll %.0f min ago. Of %d Dublin trip sightings, %d matched the timetable",
                 age, dublin, matched)
        stale = (total > 500 and known < total / 2) or (dublin > 500 and matched < dublin / 2)
        if stale:
            log.warning("Live trips do not match the timetable; reloading it")
            gtfs_static.refresh(conn, settings, force=True)
    return 0


if __name__ == "__main__":
    setup_logging()
    sys.exit(main())
