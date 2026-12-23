"""Train the delay model and promote it only if it beats simple baselines.

Run: python -m busdelay.train      (exit code 99 = not enough data yet)

The model predicts how far the delay will move from its current value. It is
judged on the most recent days, which it has never seen, against two baselines:
  persistence - the bus stays exactly as late as it is now
  feed        - the NTA's own forecast for that stop
"""
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.inspection import permutation_importance
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OrdinalEncoder

from .config import Settings
from .db import connect, setup_logging
from .features import CATEGORICAL, FEATURES, LABELS, NUMERIC, build_features

log = logging.getLogger("busdelay.train")
NOT_ENOUGH_DATA = 99
QUANTILES = {"p10": 0.1, "p50": 0.5, "p90": 0.9}
HORIZON_BINS = [0, 7.5, 15, 25, 37.5, 61]
HORIZON_LABELS = ["5", "10", "20", "30", "45"]


def make_model(quantile):
    encode = ColumnTransformer(
        [("route", OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=np.nan,
                                  max_categories=200), CATEGORICAL),
         ("rest", "passthrough", NUMERIC)])
    return Pipeline([("encode", encode), ("model", HistGradientBoostingRegressor(
        loss="quantile", quantile=quantile, learning_rate=0.08, max_iter=300, max_leaf_nodes=31,
        min_samples_leaf=100, l2_regularization=1.0, categorical_features=[0],
        early_stopping=False, random_state=7))])


def load_rows(conn, limit):
    """Labelled rows. If there are too many, whole trips are sampled at random."""
    total = conn.execute("select count(*) from analytics.fct_forecast").fetchone()[0]
    share = min(1.0, limit / total) if total else 1.0
    cur = conn.execute("""
        select snapshot_at, service_date, trip_id, route_key, direction_id, n_stops,
               current_sequence, target_sequence, current_delay_s, earlier_delay_s, route_delay_s,
               network_delay_s, feed_delay_s, horizon_min, actual_delay_s
        from analytics.fct_forecast
        where abs(hashtext(trip_id || service_date::text)::bigint) %% 10000 < %s
        order by snapshot_at""", (int(share * 10000),))
    return pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])


def full_days(dates):
    """Days with a reasonable amount of data. At 03:20 'today' is only a few night buses."""
    counts = pd.Series(list(dates)).value_counts()
    return sorted(counts[counts >= 0.2 * counts.median()].index)


def split_dates(dates):
    """Hold out the latest fifth of the full days (at least one), and anything after them."""
    full = full_days(dates)
    first_test = full[-max(1, round(len(full) * 0.2))]
    ordered = sorted(set(dates))
    return [d for d in ordered if d < first_test], [d for d in ordered if d >= first_test]


def mae(actual, predicted):
    return float(np.mean(np.abs(np.asarray(actual, float) - np.asarray(predicted, float))))


def predict(models, features, current_delay):
    """Return p10, p50, p90 delays in seconds, never crossing each other."""
    stacked = np.column_stack([models[name].predict(features) for name in QUANTILES])
    return np.sort(stacked, axis=1) + np.asarray(current_delay, float)[:, None]


def fit(rows):
    features = build_features(rows)
    change = (rows["actual_delay_s"] - rows["current_delay_s"]).astype(float)
    return {name: make_model(q).fit(features, change) for name, q in QUANTILES.items()}


def evaluate(models, test):
    features = build_features(test)
    predicted = predict(models, features, test["current_delay_s"])
    actual = test["actual_delay_s"].to_numpy(float)
    errors = pd.DataFrame({
        "horizon": pd.cut(test["horizon_min"], HORIZON_BINS, labels=HORIZON_LABELS,
                          include_lowest=True).to_numpy(),
        "model": np.abs(actual - predicted[:, 1]),
        "persistence": np.abs(actual - test["current_delay_s"].to_numpy(float)),
        "feed": np.abs(actual - test["feed_delay_s"].to_numpy(float))})
    table = errors.groupby("horizon", observed=True).agg(
        rows=("model", "size"), model=("model", "mean"),
        persistence=("persistence", "mean"), feed=("feed", "mean")).round(1)
    sample = test.sample(min(5000, len(test)), random_state=7)
    ranked = permutation_importance(
        models["p50"], build_features(sample),
        (sample["actual_delay_s"] - sample["current_delay_s"]).astype(float),
        scoring="neg_mean_absolute_error", n_repeats=3, random_state=7)
    return {
        "mae_model_s": mae(actual, predicted[:, 1]),
        "mae_persistence_s": mae(actual, test["current_delay_s"]),
        "mae_feed_s": mae(actual, test["feed_delay_s"]),
        "interval_coverage": float(np.mean((actual >= predicted[:, 0]) & (actual <= predicted[:, 2]))),
        "by_horizon": [{"horizon": str(i), **{k: float(v) for k, v in r.items()}}
                       for i, r in table.iterrows()],
        "importance": sorted(({"feature": LABELS[f], "seconds": round(float(v), 2)}
                              for f, v in zip(FEATURES, ranked.importances_mean, strict=True)),
                             key=lambda item: -item["seconds"])}


def main():
    settings = Settings()
    with connect(settings) as conn:
        rows = load_rows(conn, settings.max_train_rows)
        conn.commit()
        days = len(full_days(rows["service_date"])) if len(rows) else 0
        if len(rows) < settings.min_train_rows or days < settings.min_train_days:
            log.info("Not enough data yet: %d rows over %d days (need %d rows over %d days)",
                     len(rows), days, settings.min_train_rows, settings.min_train_days)
            return NOT_ENOUGH_DATA

        train_dates, test_dates = split_dates(rows["service_date"])
        train = rows[rows["service_date"].isin(train_dates)]
        test = rows[rows["service_date"].isin(test_dates)]
        log.info("Training on %d rows, testing on %d", len(train), len(test))
        scores = evaluate(fit(train), test)
        best_baseline = min(scores["mae_persistence_s"], scores["mae_feed_s"])
        promoted = scores["mae_model_s"] < best_baseline
        reason = ("beats both baselines on unseen days" if promoted
                  else "does not beat the baselines; the previous model stays live")

        artifact = None
        if promoted:
            # Checked on held-out days above; now learn from every day before going live.
            folder = Path(settings.model_dir)
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{settings.db_name}_{datetime.now(timezone.utc):%Y%m%dT%H%M%S}.joblib"
            joblib.dump(fit(rows), path, compress=3)
            artifact = path.name
        conn.execute("""
            insert into ml.model_runs (promoted, reason, train_rows, test_rows, train_from, train_to,
              test_from, test_to, mae_model_s, mae_persistence_s, mae_feed_s, interval_coverage,
              by_horizon, importance, artifact)
            values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (promoted, reason, len(train), len(test), train_dates[0], train_dates[-1],
             test_dates[0], test_dates[-1], scores["mae_model_s"], scores["mae_persistence_s"],
             scores["mae_feed_s"], scores["interval_coverage"], json.dumps(scores["by_horizon"]),
             json.dumps(scores["importance"]), artifact))
    log.info("Average error: model %.0fs, no-change %.0fs, NTA forecast %.0fs. Promoted: %s (%s)",
             scores["mae_model_s"], scores["mae_persistence_s"], scores["mae_feed_s"], promoted, reason)
    return 0


if __name__ == "__main__":
    setup_logging()
    sys.exit(main())
