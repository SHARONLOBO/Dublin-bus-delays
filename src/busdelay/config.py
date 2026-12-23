"""All settings come from environment variables (see .env.example)."""
import os
from dataclasses import dataclass, field

from psycopg.conninfo import make_conninfo


def _env(name, default=""):
    value = os.environ.get(name, "")
    return value if value != "" else default


@dataclass(frozen=True)
class Settings:
    db_host: str = field(default_factory=lambda: _env("DB_HOST", "localhost"))
    db_port: int = field(default_factory=lambda: int(_env("DB_PORT", "5432")))
    db_name: str = field(default_factory=lambda: _env("DB_NAME", "busdelay"))
    db_user: str = field(default_factory=lambda: _env("DB_USER", "busdelay"))
    db_password: str = field(default_factory=lambda: _env("DB_PASSWORD"))

    api_key: str = field(default_factory=lambda: _env("NTA_API_KEY"))
    feed_url: str = field(default_factory=lambda: _env(
        "NTA_FEED_URL", "https://api.nationaltransport.ie/gtfsr/v2/TripUpdates"))
    static_url: str = field(default_factory=lambda: _env(
        "GTFS_STATIC_URL",
        "https://www.transportforireland.ie/transitData/Data/GTFS_Realtime.zip"))
    # Case-insensitive regex on agency_name. Only these operators are stored.
    agency_pattern: str = field(default_factory=lambda: _env(
        "AGENCY_PATTERN", "dublin bus|go-ahead"))

    # The NTA fair usage policy allows one call per key every 60 seconds.
    poll_seconds: int = field(default_factory=lambda: max(60, int(_env("POLL_SECONDS", "65"))))
    snapshot_minutes: int = field(default_factory=lambda: int(_env("SNAPSHOT_MINUTES", "10")))

    model_dir: str = field(default_factory=lambda: _env("MODEL_DIR", "./models"))
    min_train_rows: int = field(default_factory=lambda: int(_env("MIN_TRAIN_ROWS", "5000")))
    min_train_days: int = field(default_factory=lambda: int(_env("MIN_TRAIN_DAYS", "3")))
    max_train_rows: int = field(default_factory=lambda: int(_env("MAX_TRAIN_ROWS", "600000")))
    raw_retention_days: int = field(default_factory=lambda: int(_env("RAW_RETENTION_DAYS", "30")))

    @property
    def dsn(self):
        return make_conninfo(host=self.db_host, port=self.db_port, dbname=self.db_name,
                             user=self.db_user, password=self.db_password)


# Delays outside this range are treated as feed errors. The NTA feed is known to
# send some delays that are roughly minus the current Unix timestamp.
MIN_DELAY_S = -30 * 60
MAX_DELAY_S = 2 * 60 * 60

TIMEZONE = "Europe/Dublin"
