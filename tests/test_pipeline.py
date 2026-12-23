"""End to end against the simulated city, where the true delays are known."""
import threading
from datetime import datetime, timezone

import numpy as np
import pytest
import requests

from busdelay import collector, gtfs_static
from busdelay.config import Settings
from busdelay.features import FEATURES, build_features
from busdelay.feed import FeedError, fetch, parse
from busdelay.simulate import City, history, serve
from busdelay.train import split_dates


def test_recorded_delays_match_the_truth_and_ids_can_change(conn):
    end = datetime(2026, 12, 17, 13, 0, tzinfo=timezone.utc)
    history(conn, Settings(), days=1.3, step_s=180, end=end)
    cities = {"1": City(version=1), "2": City(version=2)}
    rows = conn.execute("select service_date, trip_id, stop_sequence, delay_s from raw.stop_delays").fetchall()
    errors = np.array([d - cities[t[0]].delays(day, t)[s - 1] for day, t, s, d in rows])
    assert len(rows) > 5000
    assert np.abs(errors).mean() < 10 and abs(errors.mean()) < 2
    assert {t[0] for _, t, _, _ in rows} == {"1", "2"}          # both timetable versions
    assert conn.execute("select count(*) from gtfs.routes").fetchone()[0] == 10


def test_simulated_data_is_never_mixed_with_real_data(conn):
    conn.execute("insert into raw.polls (polled_at, ok) values (now(), true)")
    with pytest.raises(SystemExit):
        history(conn, Settings(), days=1)


def test_fake_api_and_timetable_download(conn, monkeypatch):
    server = serve(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    monkeypatch.setenv("GTFS_STATIC_URL", f"{base}/gtfs.zip")
    try:
        assert gtfs_static.refresh(conn, Settings()) is True
        assert gtfs_static.refresh(conn, Settings()) is False   # unchanged, so skipped
        with pytest.raises(FeedError) as wrong_key:
            fetch(f"{base}/TripUpdates", "wrong")
        assert wrong_key.value.status == 401
        assert parse(fetch(f"{base}/TripUpdates", "demo")).feed_at
        with pytest.raises(FeedError) as too_soon:
            fetch(f"{base}/TripUpdates", "demo", requests)
        assert too_soon.value.status == 429
    finally:
        server.shutdown()


def test_no_matching_operator_lists_the_choices(conn, monkeypatch, tmp_path):
    monkeypatch.setenv("AGENCY_PATTERN", "nobody")
    path = tmp_path / "gtfs.zip"
    City().write_zip(path)
    with pytest.raises(ValueError, match="Some Other Operator"):
        gtfs_static.load_zip(conn, path, Settings())


def test_poll_gap_never_drops_below_a_minute_and_backs_off(monkeypatch):
    monkeypatch.setenv("POLL_SECONDS", "10")
    settings = Settings()
    assert collector.next_delay(settings, 0) == 60
    assert collector.next_delay(settings, 2) == 240
    assert collector.next_delay(settings, 9) == 600
    assert collector.next_delay(settings, 1, retry_after=900) == 900


def test_newest_full_days_are_held_out():
    train, test = split_dates([1] * 90 + [2] * 100 + [3] * 110 + [4] * 100 + [5] * 100 + [6] * 3)
    assert (train, test) == ([1, 2, 3, 4], [5, 6])      # day 6 alone is too small to judge a model


def test_christmas_counts_as_a_holiday():
    import pandas as pd
    row = dict(snapshot_at=pd.Timestamp("2026-12-25 12:00", tz="UTC"), route_key="Dublin Bus 1",
               current_delay_s=60, feed_delay_s=90, earlier_delay_s=None, route_delay_s=30.0,
               network_delay_s=20.0, horizon_min=10.0, target_sequence=9, current_sequence=5, n_stops=40,
               direction_id=0)
    out = build_features(pd.DataFrame([row]))
    assert list(out) == FEATURES
    assert out["day_type"][0] == 2 and out["hour"][0] == 12 and out["feed_gap_s"][0] == 30
