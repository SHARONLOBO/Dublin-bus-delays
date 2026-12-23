"""Features shared by training and live scoring, so the two can never differ."""
from functools import lru_cache

import holidays
import numpy as np
import pandas as pd

from .config import TIMEZONE

CATEGORICAL = ["route_key"]
NUMERIC = ["current_delay_s", "feed_gap_s", "earlier_change_s", "route_gap_s", "network_gap_s",
           "horizon_min", "stops_ahead", "progress", "direction_id", "hour", "weekday", "day_type"]
FEATURES = CATEGORICAL + NUMERIC

LABELS = {
    "route_key": "Route", "current_delay_s": "Delay right now",
    "feed_gap_s": "NTA forecast vs delay now", "earlier_change_s": "Change over last 10 min",
    "route_gap_s": "Other buses on the route", "network_gap_s": "Buses across the city",
    "horizon_min": "Minutes ahead", "stops_ahead": "Stops ahead",
    "progress": "Position along route", "direction_id": "Direction", "hour": "Time of day",
    "weekday": "Day of week", "day_type": "Weekday, weekend or holiday",
}


@lru_cache
def irish_holidays():
    return holidays.country_holidays("IE")


def build_features(df):
    """Expects the columns of raw.forecast_snapshots."""
    local = pd.to_datetime(df["snapshot_at"], utc=True).dt.tz_convert(TIMEZONE)
    current = df["current_delay_s"].astype(float)
    dates = local.dt.date
    calendar = irish_holidays()
    is_holiday = dates.map({d: d in calendar for d in dates.unique()}).astype(bool)
    weekday = local.dt.day_of_week
    out = pd.DataFrame({
        "route_key": df["route_key"].astype(object),
        "current_delay_s": current,
        "feed_gap_s": df["feed_delay_s"].astype(float) - current,
        "earlier_change_s": current - df["earlier_delay_s"].astype(float),
        "route_gap_s": df["route_delay_s"].astype(float) - current,
        "network_gap_s": df["network_delay_s"].astype(float) - current,
        "horizon_min": df["horizon_min"].astype(float),
        "stops_ahead": (df["target_sequence"] - df["current_sequence"]).astype(float),
        "progress": df["current_sequence"] / df["n_stops"].clip(lower=1),
        "direction_id": df["direction_id"].astype(float),
        "hour": local.dt.hour + local.dt.minute / 60,
        "weekday": weekday.astype(float),
        # 0 weekday, 1 Saturday, 2 Sunday or public holiday
        "day_type": np.where(is_holiday | (weekday == 6), 2.0, np.where(weekday == 5, 1.0, 0.0)),
    }, index=df.index)
    return out[FEATURES]
