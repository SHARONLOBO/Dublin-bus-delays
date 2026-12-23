"""Load the published timetable.  Run: python -m busdelay.gtfs_static [--force]

The zip covers every operator with live data (over 600 MB unzipped), so files are
streamed and only the operators matching AGENCY_PATTERN are kept.
"""
import argparse
import csv
import io
import logging
import re
import tempfile
import zipfile

import requests

from .config import Settings
from .db import connect, setup_logging

log = logging.getLogger("busdelay.gtfs_static")


def operator_name(agency_name):
    """Short, stable operator names (the feed's own spelling varies)."""
    lowered = agency_name.lower()
    if "dublin bus" in lowered:
        return "Dublin Bus"
    if "go-ahead" in lowered:
        return "Go-Ahead Ireland"
    return agency_name.strip()


def parse_seconds(value):
    hours, minutes, seconds = value.strip().split(":")
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds)


def _rows(archive, name):
    member = next((n for n in archive.namelist() if n.split("/")[-1] == name), None)
    if member is None:
        raise ValueError(f"{name} is missing from the timetable zip")
    with archive.open(member) as raw:
        yield from csv.DictReader(io.TextIOWrapper(raw, "utf-8-sig", newline=""))


def _stop_times(archive, trip_ids):
    """Yield (trip_id, sequence, stop_id, seconds), filling blank times linearly."""
    current, block = None, []

    def flush():
        block.sort(key=lambda r: r[0])
        known = [i for i, r in enumerate(block) if r[2] is not None]
        if not known:
            return
        for i, (sequence, stop_id, seconds) in enumerate(block):
            if seconds is None:
                before = max((k for k in known if k < i), default=None)
                after = min((k for k in known if k > i), default=None)
                if before is None or after is None:
                    continue
                start, end = block[before][2], block[after][2]
                seconds = round(start + (end - start) * (i - before) / (after - before))
            yield current, sequence, stop_id, seconds

    for row in _rows(archive, "stop_times.txt"):
        trip_id = row["trip_id"]
        if trip_id != current:
            if block:
                yield from flush()
            current, block = trip_id, []
        if trip_id in trip_ids:
            text = row.get("arrival_time") or row.get("departure_time") or ""
            block.append((int(row["stop_sequence"]), row["stop_id"],
                          parse_seconds(text) if text.strip() else None))
    if block:
        yield from flush()


def load_zip(conn, path, settings, source="file", version=None):
    """Replace the current timetable in one transaction."""
    pattern = re.compile(settings.agency_pattern, re.IGNORECASE)
    with zipfile.ZipFile(path) as archive:
        all_agencies = {a["agency_id"]: a["agency_name"] for a in _rows(archive, "agency.txt")}
        agencies = {k: operator_name(v) for k, v in all_agencies.items() if pattern.search(v)}
        if not agencies:
            raise ValueError(f"No operator matches AGENCY_PATTERN={settings.agency_pattern!r}. "
                             f"Available: {sorted(all_agencies.values())}")
        log.info("Keeping operators: %s", sorted(all_agencies[a] for a in agencies))

        routes, route_ids = {}, {}
        for r in _rows(archive, "routes.txt"):
            operator = agencies.get(r["agency_id"])
            key = None
            if operator:
                short = (r["route_short_name"] or r["route_long_name"]).strip()
                key = f"{operator} {short}"
                routes[key] = (key, operator, short, r.get("route_long_name"))
            route_ids[r["route_id"]] = key

        trips = {}
        for t in _rows(archive, "trips.txt"):
            key = route_ids.get(t["route_id"])
            if key:
                trips[t["trip_id"]] = (key, int(t.get("direction_id") or 0), t.get("trip_headsign"))
        log.info("%d routes, %d trips; loading stop times", len(routes), len(trips))

        with conn.transaction():
            for table in ("route_ids", "trips", "stop_times"):
                conn.execute(f"drop table if exists gtfs.{table}_new")
                conn.execute(f"create table gtfs.{table}_new (like gtfs.{table} including all)")
            stop_counts, stop_ids, n_times = {}, set(), 0
            with conn.cursor() as cur:
                with cur.copy("copy gtfs.route_ids_new from stdin") as copy:
                    for item in route_ids.items():
                        copy.write_row(item)
                with cur.copy("copy gtfs.stop_times_new from stdin") as copy:
                    for row in _stop_times(archive, trips):
                        copy.write_row(row)
                        stop_counts[row[0]] = max(stop_counts.get(row[0], 0), row[1])
                        stop_ids.add(row[2])
                        n_times += 1
                with cur.copy("copy gtfs.trips_new from stdin") as copy:
                    for trip_id, count in stop_counts.items():
                        copy.write_row((trip_id, *trips[trip_id], count))
                if not n_times:
                    raise ValueError("The timetable has no stop times for the chosen operators")
                cur.executemany(
                    """insert into gtfs.routes (route_key, operator, route_short_name, route_long_name)
                       values (%s, %s, %s, %s)
                       on conflict (route_key) do update
                       set route_long_name = excluded.route_long_name, updated_at = now()""",
                    list(routes.values()))
                cur.executemany(
                    """insert into gtfs.stops (stop_id, stop_code, stop_name, lat, lon)
                       values (%s, %s, %s, %s, %s)
                       on conflict (stop_id) do update set stop_code = excluded.stop_code,
                         stop_name = excluded.stop_name, lat = excluded.lat, lon = excluded.lon,
                         updated_at = now()""",
                    [(s["stop_id"], s.get("stop_code") or None, s["stop_name"],
                      float(s["stop_lat"]) if s.get("stop_lat") else None,
                      float(s["stop_lon"]) if s.get("stop_lon") else None)
                     for s in _rows(archive, "stops.txt") if s["stop_id"] in stop_ids])
            for table in ("route_ids", "trips", "stop_times"):
                conn.execute(f"drop table gtfs.{table}")
                conn.execute(f"alter table gtfs.{table}_new rename to {table}")
            conn.execute("analyze gtfs.stop_times")
            conn.execute("analyze gtfs.trips")
            conn.execute(
                "insert into ops.gtfs_loads (source, version, routes, trips, stop_times) "
                "values (%s, %s, %s, %s, %s)",
                (source, version, len(routes), len(stop_counts), n_times))
    log.info("Timetable loaded: %d trips, %d stop times", len(stop_counts), n_times)


def refresh(conn, settings, force=False):
    """Download and load the timetable if it changed. Returns True if loaded."""
    head = requests.head(settings.static_url, timeout=60, allow_redirects=True)
    version = head.headers.get("ETag") or head.headers.get("Last-Modified")
    last = conn.execute("select version from ops.gtfs_loads order by loaded_at desc limit 1").fetchone()
    conn.commit()
    if not force and version and last and last[0] == version:
        log.info("Timetable unchanged (%s)", version)
        return False
    log.info("Downloading %s", settings.static_url)
    with tempfile.TemporaryFile() as handle:
        with requests.get(settings.static_url, stream=True, timeout=(30, 300)) as response:
            response.raise_for_status()
            for chunk in response.iter_content(1 << 20):
                handle.write(chunk)
        handle.seek(0)
        load_zip(conn, handle, settings, settings.static_url, version)
    conn.commit()
    return True


if __name__ == "__main__":
    setup_logging()
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="reload even if unchanged")
    args = parser.parse_args()
    with connect(attempts=10) as connection:
        refresh(connection, Settings(), args.force)
