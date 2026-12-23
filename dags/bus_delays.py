"""Three schedules around one continuously running collector.

  hourly_transform  health check, then rebuild the dbt models
  score_live        predict delays for buses on the road, every 5 minutes
  nightly           rebuild, refresh the timetable, retrain, tidy up

Python and dbt run from their own virtual environments, so their dependencies
cannot clash with Airflow's.
"""
import os
from datetime import timedelta

import pendulum
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

PYTHON = os.environ.get("PIPELINE_PYTHON", "/opt/pipeline/bin/python")
DBT = os.environ.get("DBT_BIN", "/opt/dbt/bin/dbt")
DBT_DIR = os.environ.get("DBT_DIR", "/opt/busdelay/dbt")

# Target and log paths sit outside the project folder, which may be read-only.
DBT_BUILD = (f"{DBT} build --project-dir {DBT_DIR} --profiles-dir {DBT_DIR} "
             "--target-path /tmp/dbt-target --log-path /tmp/dbt-logs")

common = {
    "start_date": pendulum.datetime(2026, 1, 1, tz="Europe/Dublin"),
    "catchup": False,
    "max_active_runs": 1,
    "tags": ["bus-delays"],
    "default_args": {"retries": 1, "retry_delay": timedelta(minutes=2),
                     "execution_timeout": timedelta(hours=1)},
}


def module(task_id, name, **kwargs):
    # Exit code 99 means "nothing to do yet" and shows as skipped, not failed.
    return BashOperator(task_id=task_id, bash_command=f"{PYTHON} -m busdelay.{name}",
                        skip_on_exit_code=99, **kwargs)


# 3 am is left free for the nightly run.
with DAG("hourly_transform", schedule="10 0-2,4-23 * * *", description="Check the feed, rebuild dbt models",
         **common):
    # Independent tasks: a silent feed turns the run red, but data already
    # collected is still transformed.
    module("check_feed", "health", retries=0)
    BashOperator(task_id="dbt_build", bash_command=DBT_BUILD, pool="dbt")

with DAG("score_live", schedule="*/5 * * * *", description="Predict delays for running buses", **common):
    module("score", "score", retries=0)

with DAG("nightly", schedule="20 3 * * *", description="Refresh timetable, retrain, tidy up", **common):
    build = BashOperator(task_id="dbt_build", bash_command=DBT_BUILD, pool="dbt")
    timetable = module("refresh_timetable", "gtfs_static")
    train = module("train_model", "train")
    prune = module("prune_old_rows", "maintenance", trigger_rule="none_failed")
    build >> timetable
    build >> train >> prune
