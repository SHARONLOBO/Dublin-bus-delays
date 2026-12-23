"""Predict delays for every bus on the road.  Run: python -m busdelay.score"""
import logging
import sys
from pathlib import Path

import joblib
import pandas as pd

from .config import Settings
from .db import connect, setup_logging
from .features import build_features
from .train import NOT_ENOUGH_DATA, predict

log = logging.getLogger("busdelay.score")

LOG_FOR_ACCURACY = """
insert into ml.prediction_log (snapshot_at, service_date, trip_id, target_sequence, horizon_min,
  current_delay_s, feed_delay_s, p10_s, p50_s, p90_s, run_id)
select distinct on (a.trip_id, a.service_date, h.minutes)
  a.snapshot_at, a.service_date, a.trip_id, a.target_sequence, a.horizon_min,
  a.current_delay_s, a.feed_delay_s, p.p10_s, p.p50_s, p.p90_s, p.run_id
from t_scored a
join ml.live_predictions p using (trip_id, service_date, target_sequence)
join (values (10), (20), (30)) h(minutes) on abs(a.horizon_min - h.minutes) <= 2.5
order by a.trip_id, a.service_date, h.minutes, abs(a.horizon_min - h.minutes), a.target_sequence
on conflict do nothing
"""


def main(settings=None, max_age_minutes=5):
    settings = settings or Settings()
    with connect(settings) as conn:
        run = conn.execute("""select run_id, artifact from ml.model_runs
                              where promoted order by run_id desc limit 1""").fetchone()
        if run is None:
            log.info("No trained model yet")
            return NOT_ENOUGH_DATA
        cur = conn.execute("""select * from live.arrivals
                              where %s::int is null or snapshot_at > now() - make_interval(mins => %s)""",
                           (max_age_minutes, max_age_minutes))
        rows = pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])
        conn.execute("delete from ml.live_predictions")
        if rows.empty:
            log.info("No buses on the road right now")
            return 0
        models = joblib.load(Path(settings.model_dir) / run[1])
        p = predict(models, build_features(rows), rows["current_delay_s"])
        with conn.cursor() as cur:
            with cur.copy("""copy ml.live_predictions (trip_id, service_date, target_sequence,
                target_stop_id, route_key, direction_id, target_scheduled_at, current_delay_s,
                feed_delay_s, p10_s, p50_s, p90_s, snapshot_at, run_id) from stdin""") as copy:
                for r, (low, mid, high) in zip(rows.itertuples(), p, strict=True):
                    copy.write_row((r.trip_id, r.service_date, r.target_sequence, r.target_stop_id,
                                    r.route_key, r.direction_id, r.target_scheduled_at,
                                    r.current_delay_s, r.feed_delay_s, low, mid, high,
                                    r.snapshot_at, run[0]))
            cur.execute("""create temp table t_scored (trip_id text, service_date date,
                target_sequence smallint, horizon_min real, current_delay_s int, feed_delay_s int,
                snapshot_at timestamptz) on commit drop""")
            with cur.copy("copy t_scored from stdin") as copy:
                for r in rows.itertuples():
                    copy.write_row((r.trip_id, r.service_date, r.target_sequence, r.horizon_min,
                                    r.current_delay_s, r.feed_delay_s, r.snapshot_at))
            cur.execute(LOG_FOR_ACCURACY)
        log.info("Scored %d upcoming stops for %d buses", len(rows), rows["trip_id"].nunique())
    return 0


if __name__ == "__main__":
    setup_logging()
    sys.exit(main())
