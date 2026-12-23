"""Check the setup step by step.  Run: python -m busdelay.doctor

Uses one API call, so stop the collector first or you may be rate limited.
"""
import sys
from collections import Counter
from datetime import datetime, timezone

import psycopg
import requests

from .config import Settings
from .db import connect
from .feed import FeedError, fetch, parse


def main():
    settings, failed = Settings(), False

    def report(ok, text):
        nonlocal failed
        failed |= not ok
        print(f"[{'OK' if ok else 'FAIL'}] {text}")

    trips = set()
    try:
        with connect(settings) as conn:
            trips = {r[0] for r in conn.execute("select trip_id from gtfs.trips")}
            routes = conn.execute("select count(*) from gtfs.routes").fetchone()[0]
        report(True, f"Database reachable: {routes} routes, {len(trips)} trips in the timetable")
        if not trips:
            print("       The timetable is empty. The collector loads it on first start.")
    except psycopg.Error as error:
        report(False, f"Database: {str(error).strip()}")
    try:
        head = requests.head(settings.static_url, timeout=30, allow_redirects=True)
        report(head.ok, f"Timetable download: HTTP {head.status_code}, "
                        f"{int(head.headers.get('Content-Length', 0)) / 1e6:.0f} MB")
    except requests.RequestException as error:
        report(False, f"Timetable download: {type(error).__name__}")
    if not settings.api_key:
        report(False, "NTA_API_KEY is empty")
        return 1
    try:
        feed = parse(fetch(settings.feed_url, settings.api_key), datetime.now(timezone.utc))
        report(True, f"Live feed: {len(feed.trips)} trips, {len(feed.updates)} stop updates, "
                     f"{len(feed.cancelled)} cancelled, {feed.n_added} added, "
                     f"{feed.rejected} impossible delays ignored; published {feed.feed_at}")
        print("       Update types:", dict(Counter(u[4] for u in feed.updates)))
        if trips and feed.trips:
            print(f"       {sum(t[0] in trips for t in feed.trips)} of these trips are Dublin buses "
                  "in the loaded timetable")
    except FeedError as error:
        report(False, f"Live feed: {error}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
