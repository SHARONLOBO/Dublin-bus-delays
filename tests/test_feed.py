from datetime import date, datetime, timezone

import pytest
from google.transit import gtfs_realtime_pb2 as pb

from busdelay.feed import FeedError, parse

NOW = datetime(2026, 12, 16, 8, 30, tzinfo=timezone.utc)


def message(**trip):
    feed = pb.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    update = feed.entity.add(id="1").trip_update
    for key, value in {"trip_id": "t", "start_date": "20261216", **trip}.items():
        setattr(update.trip, key, value)
    return feed, update


def test_reads_delay_and_time():
    feed, update = message()
    update.stop_time_update.add(stop_sequence=1).arrival.delay = 90
    update.stop_time_update.add(stop_sequence=2).departure.time = 1781600000
    out = parse(feed.SerializeToString(), NOW)
    assert [u[4:] for u in out.updates] == [("ok", 90, None), ("ok", None, 1781600000)]


def test_rejects_timestamp_sized_delay_but_keeps_the_time():
    feed, update = message()
    item = update.stop_time_update.add(stop_sequence=1)
    item.arrival.delay, item.arrival.time = -1781600000, 1781600000
    out = parse(feed.SerializeToString(), NOW)
    assert out.rejected == 1
    assert out.updates[0][4:] == ("ok", None, 1781600000)


def test_added_and_cancelled_trips_are_separated():
    feed, _ = message(schedule_relationship=pb.TripDescriptor.CANCELED)
    feed.entity.add(id="2").trip_update.trip.schedule_relationship = pb.TripDescriptor.ADDED
    out = parse(feed.SerializeToString(), NOW)
    assert out.cancelled == [("t", date(2026, 12, 16))]
    assert out.n_added == 1 and out.trips == []


def test_missing_date_after_midnight_is_the_previous_service_day():
    feed, _ = message(start_date="")
    out = parse(feed.SerializeToString(), datetime(2026, 12, 17, 1, 0, tzinfo=timezone.utc))
    assert out.trips[0][2] == date(2026, 12, 16)


def test_garbage_is_a_feed_error():
    with pytest.raises(FeedError):
        parse(b"<html>Service unavailable</html>", NOW)
