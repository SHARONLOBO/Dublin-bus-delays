# Dublin bus delay tracker and predictor

Collects live bus data from the National Transport Authority (NTA) every minute, works out how late every
Dublin bus is at every stop, shows which routes run late, and predicts how late a bus will be further along
its route.

**To run it, follow [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).**

```mermaid
flowchart LR
  NTA[NTA live feed] -->|every 65 s| C[Collector]
  TT[NTA timetable] -->|nightly| P[(PostgreSQL)]
  C --> P
  P --> D[dbt: facts, marts, tests]
  D --> P
  P --> M[scikit-learn: train nightly, score every 5 min]
  M --> P
  P --> S[Streamlit dashboard]
  A[Airflow] -.schedules.-> D & M & TT
```

## What is in the dashboard

| Page | Answers |
|---|---|
| Live | Where are the buses, and how late are they now? |
| My bus | When will my bus reach my stop, and how late is this route usually? |
| Routes | Which routes, hours and stops are worst? |
| Model and data | Do the predictions beat the NTA's own forecast? Is collection healthy? |

## Design decisions

- **The collector is a service, not an Airflow task.** It must run every minute without gaps, and a missed
  minute can never be collected again. Airflow runs everything that can be retried.
- **One call per minute.** The NTA's usage policy allows one call per key every 60 seconds. The code enforces that floor
  and backs off when refused.
- **What counts as the actual delay.** The feed publishes estimates, not arrivals. The last estimate made as
  a bus is due at a stop is stored as its delay there.
- **History is keyed on route number.** The NTA's `route_id` and `trip_id` change with every timetable
  upload, so each row stores its route, stop and scheduled time when it is collected.
- **No look-ahead leakage.** Every 10 minutes the collector saves what was known about stops 5 to 45 minutes
  ahead. The outcome is joined on later. Live scoring uses the same columns and the same feature code.
- **The model has to earn its place.** It is tested on the most recent days, which it has not seen. It goes
  live only if it beats both "nothing changes" and the NTA's own forecast.
- **Bad data is expected.** The feed sometimes sends delays equal to minus the current timestamp. Anything
  outside -30 minutes to +2 hours is ignored and counted.

## Layout

```
src/busdelay/     collector, timetable loader, features, training, scoring, simulator
dbt/              staging views, facts, marts, data tests, a unit test
dags/             three Airflow schedules
dashboard/        Streamlit app
docker/           two Dockerfiles and start-up scripts
tests/            pytest suite (needs PostgreSQL)
```

| Airflow DAG | When | Does |
|---|---|---|
| `hourly_transform` | 10 past each hour | Checks the feed is alive, runs `dbt build` |
| `score_live` | every 5 minutes | Predicts delays for buses on the road |
| `nightly` | 03:20 | dbt, timetable refresh, training, clean-up |

## Limits

- Buses the NTA adds outside the timetable are not tracked, because there is nothing to be late against.
- A bus appears on the map at its next stop, not at its GPS position.
- Go-Ahead Ireland also runs some routes in Kildare; they are included.
- Results from the demo are simulated and say nothing about real buses.

## Development

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt -r requirements-dashboard.txt -r requirements-dev.txt -e .
export DB_PASSWORD=...        # from .env, with the postgres container running
pytest && ruff check .
```

## Data and licence

Contains public transport data from the [National Transport Authority](https://www.nationaltransport.ie/),
licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) and provided "as is". The NTA is not
responsible for errors or inaccuracies. This is an independent project.
