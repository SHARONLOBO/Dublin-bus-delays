#!/bin/bash
# Prepare the Airflow database, login and the one-at-a-time dbt pool.
set -euo pipefail
airflow db migrate
airflow pools set dbt 1 "Only one dbt run at a time"
python - <<'PY'
import json, os
path = os.environ["AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_PASSWORDS_FILE"]
with open(path, "w") as handle:
    json.dump({"admin": os.environ["AIRFLOW_ADMIN_PASSWORD"]}, handle)
os.chmod(path, 0o600)
PY
echo "Airflow is ready"
