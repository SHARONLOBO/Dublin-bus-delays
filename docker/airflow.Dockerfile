# Airflow, plus separate environments for the pipeline and for dbt.
FROM apache/airflow:3.4.1-python3.12

USER root
RUN mkdir -p /opt/pipeline /opt/dbt /opt/busdelay /models && chown -R airflow:0 /opt/pipeline /opt/dbt /opt/busdelay /models
USER airflow

WORKDIR /opt/busdelay
COPY --chown=airflow:0 requirements.txt requirements-dbt.txt pyproject.toml ./
# The image sets PIP_USER and a constraints file; neither applies inside these environments.
RUN python -m venv /opt/dbt \
 && PIP_USER=false PIP_CONSTRAINT= /opt/dbt/bin/pip install --no-cache-dir -r requirements-dbt.txt \
 && python -m venv /opt/pipeline \
 && PIP_USER=false PIP_CONSTRAINT= /opt/pipeline/bin/pip install --no-cache-dir -r requirements.txt
COPY --chown=airflow:0 src ./src
RUN PIP_USER=false PIP_CONSTRAINT= /opt/pipeline/bin/pip install --no-cache-dir --no-deps .
COPY --chown=airflow:0 dbt ./dbt
COPY --chown=airflow:0 dags /opt/airflow/dags
WORKDIR /opt/airflow
