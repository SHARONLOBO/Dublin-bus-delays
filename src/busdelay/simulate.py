"""Made-up buses that speak the real protocols, for demos and tests.

  python -m busdelay.simulate history --days 14   fill the database with simulated history
  python -m busdelay.simulate serve               imitate the NTA API on port 8900

Routes are deliberately fictional (S1, S2, ...) so nobody mistakes the output for
a finding about a real Dublin bus. The feed is encoded as protobuf and read back
by the production parser, and it includes the awkward things the real one does.
"""
import argparse
import csv
import io
import logging
import math
import random
import time
import zipfile
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

from google.transit import gtfs_realtime_pb2 as pb

from . import gtfs_static
from .config import TIMEZONE, Settings
from .db import connect, migrate, setup_logging
from .feed import parse
from .ingest import ingest

log = logging.getLogger("busdelay.simulate")
TZ = ZoneInfo(TIMEZONE)
CENTRE = (53.3478, -6.2597)
N_ROUTES, N_STOPS = 10, 26


class City:
    """A small timetable plus a repeatable 'true' delay for every trip."""

    def __init__(self, seed=11, version=1):
        self.seed, self.version = seed, version
        rng = random.Random(seed)
        self.stops, self.routes = {}, []
        for r in range(N_ROUTES):
            angle = 2 * math.pi * r / N_ROUTES + rng.uniform(-.2, .2)
            line = []
            for i in range(N_STOPS):
                t = (i - N_STOPS / 2) / (N_STOPS / 2)
                bend = 0.25 * math.sin(3 * t + r)
                lat = CENTRE[0] + 0.075 * (t * math.sin(angle) + bend * math.cos(angle)) * 0.9
                lon = CENTRE[1] + 0.125 * (t * math.cos(angle) - bend * math.sin(angle)) * 0.9
                stop_id = f"SIM{r:02d}{i:02d}"
                self.stops[stop_id] = (f"9{r:02d}{i:02d}", f"Sim Stop {r + 1}-{i + 1}", lat, lon)
                line.append(stop_id)
            self.routes.append({"line": line, "gaps": [rng.randint(80, 150) for _ in line],
                                "headway": rng.choice([12, 15, 20]), "stress": rng.uniform(.4, 1.8)})
        self.trips = {}
        for r, route in enumerate(self.routes):
            for direction in (0, 1):
                line = route["line"][::-1] if direction else route["line"]
                for n, start in enumerate(range(6 * 60 + r, 23 * 60 + 40, route["headway"])):
                    seconds, times = start * 60, []
                    for gap in route["gaps"]:
                        times.append(seconds)
                        seconds += gap
                    self.trips[f"{version}_{r}{direction}{n:03d}"] = (r, direction, n, line, times)

    def write_zip(self, handle):
        def add(archive, name, header, rows):
            text = io.StringIO()
            writer = csv.writer(text, lineterminator="\r\n")
            writer.writerow(header)
            writer.writerows(rows)
            archive.writestr(name, "\ufeff" + text.getvalue())

        def clock(s):
            return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"

        v = self.version
        with zipfile.ZipFile(handle, "w", zipfile.ZIP_DEFLATED) as z:
            add(z, "agency.txt", ["agency_id", "agency_name", "agency_url", "agency_timezone"],
                [["1", "Simulated Dublin Bus", "https://example.com", "Europe/London"],
                 ["2", "Some Other Operator", "https://example.com", "Europe/London"]])
            add(z, "routes.txt",
                ["route_id", "agency_id", "route_short_name", "route_long_name", "route_type"],
                [[f"{v}_{r}", "1", f"S{r + 1}", f"Simulated route {r + 1}", 3] for r in range(N_ROUTES)]
                + [[f"{v}_99", "2", "X", "Not Dublin", 3]])
            add(z, "trips.txt", ["route_id", "service_id", "trip_id", "trip_headsign", "direction_id"],
                [[f"{v}_{r}", "1", trip_id, self.stops[line[-1]][1], direction]
                 for trip_id, (r, direction, _, line, _) in self.trips.items()]
                + [[f"{v}_99", "1", f"{v}_other", "Elsewhere", 0]])
            add(z, "stop_times.txt",
                ["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence"],
                [[trip_id, clock(s), clock(s), stop, i + 1]
                 for trip_id, (_, _, _, line, times) in self.trips.items()
                 for i, (stop, s) in enumerate(zip(line, times, strict=True))]
                + [[f"{v}_other", "09:00:00", "09:00:00", "SIM0000", 1]])
            add(z, "stops.txt", ["stop_id", "stop_code", "stop_name", "stop_lat", "stop_lon"],
                [[k, *values] for k, values in self.stops.items()])

    @lru_cache(maxsize=6000)  # noqa: B019 - one long-lived City per process
    def delays(self, day, trip_id):
        """True delay at each stop: rush hour, route, weather-like day effect, bad luck."""
        r, direction, n, line, times = self.trips[trip_id]
        rng = random.Random(f"{self.seed}{day}{r}{direction}{n}")
        day_rng = random.Random(f"{self.seed}{day}")
        weekend = day.weekday() >= 5
        day_factor = max(.4, day_rng.gauss(1, .3)) * (.55 if weekend else 1)
        incident = day_rng.random() < .3 and day_rng.randrange(N_ROUTES) == r
        incident_hour = day_rng.uniform(8, 19)
        delay, out = max(-30, rng.gauss(35, 60)), []
        for i, s in enumerate(times):
            hour = s / 3600
            rush = math.exp(-((hour - 8.4) / 1.1) ** 2) + 1.15 * math.exp(-((hour - 17.4) / 1.5) ** 2)
            centre = math.exp(-((i - N_STOPS / 2) / 5) ** 2)
            gain = 34 * rush * (.35 + centre) * self.routes[r]["stress"] * day_factor
            if incident and 0 <= hour - incident_hour < 1.5:
                gain += 40 * centre
            delay += gain + rng.gauss(-3, 14) - .05 * max(delay, 0) * (1 - centre)
            delay = max(delay, -45)
            out.append(round(delay))
        return out

    def feed(self, now):
        """The message the API would return at `now`."""
        message = pb.FeedMessage()
        message.header.gtfs_realtime_version = "2.0"
        message.header.timestamp = int(now.timestamp())
        local = now.astimezone(TZ)
        for day in (local.date() - timedelta(days=1), local.date()):
            midnight = datetime(day.year, day.month, day.day, 12, tzinfo=TZ).timestamp() - 43200
            clock = now.timestamp() - midnight
            for trip_id, (r, direction, n, _, times) in self.trips.items():
                if not times[0] - 1200 <= clock <= times[-1] + 5400:
                    continue
                delays = self.delays(day, trip_id)
                rng = random.Random(f"{day}{r}{direction}{n}feed")
                if clock > times[-1] + delays[-1] + 60:
                    continue
                trip = message.entity.add(id=f"T{len(message.entity)}").trip_update
                trip.trip.trip_id, trip.trip.route_id = trip_id, f"{self.version}_{r}"
                trip.trip.start_date, trip.trip.direction_id = f"{day:%Y%m%d}", direction
                if rng.random() < .01:
                    trip.trip.schedule_relationship = pb.TripDescriptor.CANCELED
                    continue
                passed = sum(s + d <= clock for s, d in zip(times, delays, strict=True))
                here = max(passed - 1, 0)
                current = delays[here] if passed else 0
                skipped = rng.randrange(3, N_STOPS) if rng.random() < .03 else None
                # Forecasts are published for every third stop and fade slowly.
                for i in range(here, N_STOPS):
                    if i == skipped:
                        trip.stop_time_update.add(
                            stop_sequence=i + 1,
                            schedule_relationship=pb.TripUpdate.StopTimeUpdate.SKIPPED)
                        continue
                    if i != here and (i - here) % 3:
                        continue
                    update = trip.stop_time_update.add(stop_sequence=i + 1,
                                                       stop_id=self.trips[trip_id][3][i])
                    delay = round(current * .985 ** (i - here))
                    if rng.random() < .1:       # some updates carry a time but no delay
                        update.arrival.time = int(midnight + times[i] + delay)
                    else:
                        update.arrival.delay = delay
                if rng.random() < .005:         # the known 'minus the timestamp' error
                    trip.stop_time_update[-1].arrival.delay = -int(now.timestamp())
        extra = message.entity.add(id="added").trip_update.trip
        extra.trip_id, extra.route_id = "extra", f"{self.version}_0"
        extra.schedule_relationship = pb.TripDescriptor.ADDED
        return message.SerializeToString()


def load_city(conn, settings, city):
    handle = io.BytesIO()
    city.write_zip(handle)
    handle.seek(0)
    gtfs_static.load_zip(conn, handle, settings, "simulated", f"v{city.version}")


def history(conn, settings, days, step_s=120, end=None, after_poll=None):
    """Replay `days` of polls ending at `end`. IDs change half way, as they do in reality.

    `after_poll(now)` is called after each committed poll.
    """
    if conn.execute("""select exists (select 1 from raw.polls)
                       and not exists (select 1 from ops.settings where key = 'simulated')""").fetchone()[0]:
        raise SystemExit("This database already holds real data. Refusing to mix in simulated data.")
    conn.execute("insert into ops.settings values ('simulated', 'true') on conflict do nothing")
    end = end or datetime.now(timezone.utc)
    now, half = end - timedelta(days=days), end - timedelta(days=days / 2)
    city, polls, day = City(version=1), 0, None
    load_city(conn, settings, city)
    while now <= end:
        if city.version == 1 and now >= half and now.astimezone(TZ).hour == 4:
            city = City(version=2)
            load_city(conn, settings, city)
        if now.astimezone(TZ).hour not in (2, 3, 4):
            ingest(conn, parse(city.feed(now), now), now, take_snapshot=polls % 5 == 0)
            polls += 1
        conn.commit()
        if after_poll:
            after_poll(now)
        if now.astimezone(TZ).date() != day:
            day = now.astimezone(TZ).date()
            log.info("Simulating %s", day)
        now += timedelta(seconds=step_s)
    log.info("%d simulated polls stored", polls)


def serve(port, min_gap_s=60, api_key="demo"):
    """Imitate the live API and timetable download, including auth and rate limit."""
    city, last = City(version=1), {"call": 0.0}
    handle = io.BytesIO()
    city.write_zip(handle)
    archive = handle.getvalue()

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, body=b"", **headers):
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key.replace("_", "-"), value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self):
            if self.path.endswith(".zip"):
                return self.reply(200, archive, ETag='"sim-1"')
            if self.headers.get("x-api-key") != api_key:
                return self.reply(401)
            if time.monotonic() - last["call"] < min_gap_s and last["call"]:
                return self.reply(429)
            last["call"] = time.monotonic()
            self.reply(200, city.feed(datetime.now(timezone.utc)))

        do_HEAD = do_GET

        def log_message(self, *args):
            log.info(*args)

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    log.info("Simulated API on port %d (key: %s)", port, api_key)
    return server


if __name__ == "__main__":
    setup_logging()
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    h = commands.add_parser("history")
    h.add_argument("--days", type=int, default=14)
    s = commands.add_parser("serve")
    s.add_argument("--port", type=int, default=8900)
    args = parser.parse_args()
    if args.command == "serve":
        serve(args.port).serve_forever()
    else:
        with connect(attempts=10, autocommit=False) as connection:
            migrate(connection)
            history(connection, Settings(), args.days)
