"""Delete old raw rows once dbt has built facts from them.  Run: python -m busdelay.maintenance"""
import logging
from pathlib import Path

from .config import Settings
from .db import connect, setup_logging

log = logging.getLogger("busdelay.maintenance")
KEEP_MODELS = 10


def main():
    settings = Settings()
    with connect(settings) as conn:
        for table, column in (("raw.stop_delays", "observed_at"),
                              ("raw.forecast_snapshots", "snapshot_at"),
                              ("ml.prediction_log", "snapshot_at")):
            deleted = conn.execute(
                f"delete from {table} where {column} < now() - make_interval(days => %s)",
                (settings.raw_retention_days,)).rowcount
            log.info("%s: %d old rows deleted", table, deleted)
        keep = {r[0] for r in conn.execute(
            """select artifact from ml.model_runs where artifact is not null
               order by run_id desc limit %s""", (KEEP_MODELS,))}
    for path in Path(settings.model_dir).glob(f"{settings.db_name}_2*.joblib"):
        if path.name not in keep:
            path.unlink()


if __name__ == "__main__":
    setup_logging()
    main()
