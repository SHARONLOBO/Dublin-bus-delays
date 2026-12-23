"""Fetch and decode the NTA GTFS-Realtime feed."""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from google.transit import gtfs_realtime_pb2 as pb

from .config import MAX_DELAY_S, MIN_DELAY_S, TIMEZONE

STOP = pb.TripUpdate.StopTimeUpdate
CANCELED = {pb.TripDescriptor.CANCELED, getattr(pb.TripDescriptor, "DELETED", 7)}
IN_TIMETABLE = {pb.TripDescriptor.SCHEDULED}


class FeedError(Exception):
    def __init__(self, message, status=None, retry_after=None):
        super().__init__(message)
        self.status, self.retry_after = status, retry_after


@dataclass
class ParsedFeed:
    feed_at: datetime | None = None
    # (trip_id, route_id, service_date, trip_delay_s)
    trips: list = field(default_factory=list)
    # (trip_id, service_date, stop_sequence, stop_id, state, delay_s, epoch)
    updates: list = field(default_factory=list)
    # (trip_id, service_date)
    cancelled: list = field(default_factory=list)
    n_added: int = 0
    rejected: int = 0


def fetch(url, api_key, session=requests):
    try:
        response = session.get(url, headers={"x-api-key": api_key, "Cache-Control": "no-cache"},
                               timeout=45)
    except requests.RequestException as error:
        raise FeedError(f"Could not reach the feed: {type(error).__name__}") from error
    if response.status_code != 200:
        retry = response.headers.get("Retry-After", "")
        hint = {401: " - check NTA_API_KEY", 403: " - check NTA_API_KEY",
                429: " - rate limited (one call per key per minute)"}.get(response.status_code, "")
        raise FeedError(f"HTTP {response.status_code}{hint}", response.status_code,
                        int(retry) if retry.isdigit() else None)
    return response.content


def plausible(delay):
    return delay is not None and MIN_DELAY_S <= delay <= MAX_DELAY_S


def _service_date(trip, now):
    if len(trip.start_date) == 8 and trip.start_date.isdigit():
        return datetime.strptime(trip.start_date, "%Y%m%d").date()
    # No date given: before 4 am, assume the bus belongs to the previous day.
    return (now.astimezone(ZoneInfo(TIMEZONE)) - timedelta(hours=4)).date()


def _event(update):
    """Return (delay, epoch, was_rejected), preferring arrival over departure."""
    rejected = False
    delay = epoch = None
    for name in ("arrival", "departure"):
        if not update.HasField(name):
            continue
        event = getattr(update, name)
        if delay is None and event.HasField("delay"):
            if plausible(event.delay):
                delay = event.delay
            else:
                rejected = True
        if epoch is None and event.HasField("time") and event.time > 0:
            epoch = event.time
    return delay, epoch, rejected


def parse(content, now=None):
    now = now or datetime.now(timezone.utc)
    message = pb.FeedMessage()
    try:
        message.ParseFromString(content)
    except Exception as error:
        raise FeedError("The response was not a valid GTFS-Realtime message") from error

    out = ParsedFeed()
    if message.header.timestamp:
        out.feed_at = datetime.fromtimestamp(message.header.timestamp, timezone.utc)
    seen = set()
    for entity in message.entity:
        if not entity.HasField("trip_update"):
            continue
        update, trip = entity.trip_update, entity.trip_update.trip
        if trip.schedule_relationship not in IN_TIMETABLE | CANCELED:
            out.n_added += 1        # added trips have no timetable to be late against
            continue
        service_date = _service_date(trip, now)
        if not trip.trip_id or (trip.trip_id, service_date) in seen:
            continue
        seen.add((trip.trip_id, service_date))
        if trip.schedule_relationship in CANCELED:
            out.cancelled.append((trip.trip_id, service_date))
            continue
        trip_delay = update.delay if update.HasField("delay") and plausible(update.delay) else None
        out.trips.append((trip.trip_id, trip.route_id, service_date, trip_delay))
        for item in update.stop_time_update:
            sequence = item.stop_sequence if item.HasField("stop_sequence") else None
            if item.schedule_relationship == STOP.SKIPPED:
                state, delay, epoch = "skipped", None, None
            elif item.schedule_relationship == STOP.NO_DATA:
                state, delay, epoch = "no_data", None, None
            else:
                delay, epoch, rejected = _event(item)
                out.rejected += rejected
                if delay is None and epoch is None:
                    continue
                state = "ok"
            out.updates.append((trip.trip_id, service_date, sequence, item.stop_id or None,
                                state, delay, epoch))
    return out
