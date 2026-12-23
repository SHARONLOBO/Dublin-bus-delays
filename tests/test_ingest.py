from datetime import date, datetime, timedelta, timezone

from busdelay.feed import ParsedFeed
from busdelay.ingest import ingest

DAY = date(2026, 12, 16)
NINE = datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc)


def timetable(conn, stops=8, gap=300):
    """One trip leaving at 09:00 with a stop every five minutes."""
    conn.execute("insert into gtfs.route_ids values ('r', 'Dublin Bus 1')")
    conn.execute("insert into gtfs.trips values ('t', 'Dublin Bus 1', 0, 'Town', %s)", (stops,))
    for i in range(stops):
        conn.execute("insert into gtfs.stop_times values ('t', %s, %s, %s)",
                     (i + 1, f"s{i + 1}", 9 * 3600 + i * gap))


def feed(*updates, trip_delay=None):
    return ParsedFeed(trips=[("t", "r", DAY, trip_delay)],
                      updates=[("t", DAY, seq, None, state, delay, None) for seq, state, delay in updates])


def ahead(conn):
    return dict(conn.execute("select target_sequence, feed_delay_s from live.arrivals").fetchall())


def test_delay_carries_forward_until_the_next_update(conn):
    timetable(conn)
    ingest(conn, feed((1, "ok", 60), (4, "ok", 180)), NINE + timedelta(minutes=7))
    assert ahead(conn) == {3: 60, 4: 180, 5: 180, 6: 180, 7: 180, 8: 180}


def test_skipped_stop_is_dropped_and_no_data_ends_the_forecast(conn):
    timetable(conn)
    ingest(conn, feed((1, "ok", 60), (4, "skipped", None), (6, "no_data", None)),
           NINE + timedelta(minutes=7))
    assert ahead(conn) == {3: 60, 5: 60}


def test_last_estimate_wins(conn):
    timetable(conn)
    ingest(conn, feed((1, "ok", 0)), NINE + timedelta(minutes=4))
    ingest(conn, feed((1, "ok", 120)), NINE + timedelta(minutes=6))
    row = conn.execute("""select delay_s, n_updates, scheduled_at from raw.stop_delays
                          where stop_sequence = 2""").fetchone()
    assert row == (120, 2, NINE + timedelta(minutes=5))


def test_bus_that_has_not_left_is_not_on_the_road(conn):
    timetable(conn)
    counts = ingest(conn, feed((1, "ok", 0)), NINE - timedelta(minutes=10))
    assert counts["trips_running"] == 0
    assert conn.execute("select count(*) from live.buses").fetchone()[0] == 0


def test_implausible_time_is_ignored(conn):
    timetable(conn)
    bad = ParsedFeed(trips=[("t", "r", DAY, None)],
                     updates=[("t", DAY, 1, None, "ok", 60, None), ("t", DAY, 4, None, "ok", None, 5)])
    ingest(conn, bad, NINE + timedelta(minutes=7))
    assert ahead(conn)[4] == 60


def test_scheduled_times_after_midnight_and_across_clock_changes(conn):
    def at(day, seconds):
        return conn.execute("select gtfs.sched_at(%s, %s)", (day, seconds)).fetchone()[0].astimezone(timezone.utc)
    assert at(date(2026, 7, 1), 25 * 3600) == datetime(2026, 7, 2, 0, 0, tzinfo=timezone.utc)
    # Clocks go forward on 28 March 2027; 09:00 is 09:00 Irish summer time.
    assert at(date(2027, 3, 28), 9 * 3600) == datetime(2027, 3, 28, 8, 0, tzinfo=timezone.utc)


def test_unknown_trip_is_counted_not_stored(conn):
    timetable(conn)
    counts = ingest(conn, ParsedFeed(trips=[("new", "r", DAY, None)]), NINE)
    assert (counts["trips_dublin"], counts["trips_matched"], counts["stops_written"]) == (1, 0, 0)
