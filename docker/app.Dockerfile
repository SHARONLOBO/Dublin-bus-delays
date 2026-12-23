# Collector, dashboard, database setup and demo.
FROM python:3.12-slim

RUN python -m venv /opt/dbt
COPY requirements-dbt.txt /tmp/
RUN /opt/dbt/bin/pip install --no-cache-dir -r /tmp/requirements-dbt.txt

WORKDIR /app
COPY requirements.txt requirements-dashboard.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-dashboard.txt
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir --no-deps .
COPY dbt ./dbt
COPY dashboard ./dashboard

ENV DBT_BIN=/opt/dbt/bin/dbt DBT_DIR=/app/dbt MODEL_DIR=/tmp/models PYTHONUNBUFFERED=1
RUN useradd --create-home app && chown -R app /app/dbt
USER app
CMD ["python", "-m", "busdelay.collector"]
