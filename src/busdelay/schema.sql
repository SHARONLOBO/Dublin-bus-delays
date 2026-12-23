-- Idempotent: safe to run on every start.
create schema if not exists gtfs;       -- published timetable
create schema if not exists raw;        -- what the collector observed
create schema if not exists live;       -- current state, replaced on every poll
create schema if not exists ml;         -- model runs and predictions
create schema if not exists ops;        -- bookkeeping
create schema if not exists analytics;  -- built by dbt

-- GTFS times count from "noon minus 12 hours" on the service day, so 25:10:00
-- is valid and clock changes are handled correctly.
create or replace function gtfs.sched_at(d date, s integer) returns timestamptz
language sql immutable parallel safe as $$
  select ((d + time '12:00') at time zone 'Europe/Dublin') - interval '12 hours'
         + s * interval '1 second'
$$;

-- NTA route_id and trip_id values change with every timetable upload, so history
-- is keyed on route_key (operator + route number), which is stable.
create table if not exists gtfs.routes (
  route_key text primary key,
  operator text not null,
  route_short_name text not null,
  route_long_name text,
  updated_at timestamptz not null default now()
);
create table if not exists gtfs.stops (
  stop_id text primary key,
  stop_code text,
  stop_name text not null,
  lat double precision,
  lon double precision,
  updated_at timestamptz not null default now()
);
-- Every route_id in the current timetable; route_key is null for other operators.
create table if not exists gtfs.route_ids (
  route_id text primary key,
  route_key text
);
create table if not exists gtfs.trips (
  trip_id text primary key,
  route_key text not null,
  direction_id smallint not null,
  headsign text,
  n_stops smallint not null
);
create table if not exists gtfs.stop_times (
  trip_id text not null,
  stop_sequence smallint not null,
  stop_id text not null,
  arrival_s integer not null,
  primary key (trip_id, stop_sequence)
);

-- One row per bus per stop: the last estimate published as the bus was due.
create table if not exists raw.stop_delays (
  service_date date not null,
  trip_id text not null,
  stop_sequence smallint not null,
  route_key text not null,
  direction_id smallint not null,
  stop_id text not null,
  scheduled_at timestamptz not null,
  delay_s integer not null,
  observed_at timestamptz not null,
  n_updates integer not null default 1,
  primary key (service_date, trip_id, stop_sequence)
);
create index if not exists stop_delays_observed_idx on raw.stop_delays using brin (observed_at);

-- What was known at a moment in time about a stop further ahead. Joined later to
-- raw.stop_delays, this gives training rows with no look-ahead leakage.
create table if not exists raw.forecast_snapshots (
  snapshot_at timestamptz not null,
  service_date date not null,
  trip_id text not null,
  target_sequence smallint not null,
  target_stop_id text not null,
  route_key text not null,
  direction_id smallint not null,
  n_stops smallint not null,
  current_sequence smallint not null,
  current_delay_s integer not null,
  earlier_delay_s integer,
  route_delay_s real,
  network_delay_s real,
  feed_delay_s integer not null,
  horizon_min real not null,
  target_scheduled_at timestamptz not null,
  primary key (snapshot_at, service_date, trip_id, target_sequence)
);

create table if not exists raw.cancelled_trips (
  service_date date not null,
  trip_id text not null,
  route_key text not null,
  first_seen_at timestamptz not null,
  primary key (service_date, trip_id)
);

create table if not exists raw.polls (
  polled_at timestamptz primary key,
  ok boolean not null,
  http_status integer,
  feed_at timestamptz,
  trips_total integer,
  trips_known_route integer,
  trips_dublin integer,
  trips_matched integer,
  trips_running integer,
  rejected_delays integer,
  stops_written integer,
  duration_ms integer,
  error text
);

create table if not exists live.buses (
  trip_id text not null,
  service_date date not null,
  route_key text not null,
  direction_id smallint not null,
  headsign text,
  next_sequence smallint not null,
  next_stop_id text not null,
  n_stops smallint not null,
  delay_s integer not null,
  polled_at timestamptz not null
);
-- Same columns as raw.forecast_snapshots, for every upcoming stop.
create unlogged table if not exists live.arrivals (like raw.forecast_snapshots);

create table if not exists ml.model_runs (
  run_id bigint generated always as identity primary key,
  trained_at timestamptz not null default now(),
  promoted boolean not null,
  reason text not null,
  train_rows integer not null,
  test_rows integer not null,
  train_from date, train_to date, test_from date, test_to date,
  mae_model_s real, mae_persistence_s real, mae_feed_s real,
  interval_coverage real,
  by_horizon jsonb,
  importance jsonb,
  artifact text
);
create table if not exists ml.live_predictions (
  trip_id text not null,
  service_date date not null,
  target_sequence smallint not null,
  target_stop_id text not null,
  route_key text not null,
  direction_id smallint not null,
  target_scheduled_at timestamptz not null,
  current_delay_s integer not null,
  feed_delay_s integer not null,
  p10_s real not null, p50_s real not null, p90_s real not null,
  snapshot_at timestamptz not null,
  run_id bigint not null
);
-- Kept so live accuracy can be measured once the bus has arrived.
create table if not exists ml.prediction_log (
  snapshot_at timestamptz not null,
  service_date date not null,
  trip_id text not null,
  target_sequence smallint not null,
  horizon_min real not null,
  current_delay_s integer not null,
  feed_delay_s integer not null,
  p10_s real not null, p50_s real not null, p90_s real not null,
  run_id bigint not null,
  primary key (snapshot_at, service_date, trip_id, target_sequence)
);

create table if not exists ops.settings (key text primary key, value text not null);
create table if not exists ops.gtfs_loads (
  loaded_at timestamptz primary key default now(),
  source text not null, version text,
  routes integer, trips integer, stop_times integer
);
