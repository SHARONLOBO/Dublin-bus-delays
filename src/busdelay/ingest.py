"""Turn one decoded feed message into database rows.

`now` is always passed in rather than read from the clock, so the simulator can
replay weeks of history through exactly the code that runs in production.
"""
import time

from .config import MAX_DELAY_S, MIN_DELAY_S

# 1. Lay the updates over the timetable. A delay applies to later stops until the
#    next update (the GTFS-Realtime propagation rule); NO_DATA ends propagation,
#    SKIPPED does not.
EXPAND = """
create temp table t_stops on commit drop as
with scheduled as (
  select f.trip_id, f.service_date, f.trip_delay_s, t.route_key, t.direction_id, t.headsign,
         t.n_stops, s.stop_sequence, s.stop_id,
         gtfs.sched_at(f.service_date, s.arrival_s) as scheduled_at
  from t_trips f
  join gtfs.trips t using (trip_id)
  join gtfs.stop_times s using (trip_id)
), matched as (
  select distinct on (u.trip_id, u.service_date, s.stop_sequence)
         u.trip_id, u.service_date, s.stop_sequence, u.state, u.delay_s, u.epoch
  from t_updates u
  join gtfs.stop_times s on s.trip_id = u.trip_id
    and (s.stop_sequence = u.stop_sequence
         or (u.stop_sequence is null and s.stop_id = u.stop_id))
  order by u.trip_id, u.service_date, s.stop_sequence
), joined as (
  select s.*, m.state,
         coalesce(m.delay_s, extract(epoch from to_timestamp(m.epoch) - s.scheduled_at)::int) as own
  from scheduled s
  left join matched m using (trip_id, service_date, stop_sequence)
), cleaned as (
  select *, case when state = 'no_data' then true
                 when state = 'ok' and own between %(min)s and %(max)s then true end as marker
  from joined
), grouped as (
  select *, count(marker) over (partition by trip_id, service_date order by stop_sequence) as grp
  from cleaned
), filled as (
  select *, case when grp = 0 then trip_delay_s
                 else max(own) filter (where marker and state = 'ok')
                      over (partition by trip_id, service_date, grp) end as delay_s
  from grouped
)
select trip_id, service_date, route_key, direction_id, headsign, n_stops, stop_sequence, stop_id,
       scheduled_at, delay_s, scheduled_at + delay_s * interval '1 second' as expected_at
from filled
where delay_s is not null and state is distinct from 'skipped'
"""

# 2. Record stops the bus is passing now. Each later poll overwrites the row, so
#    what remains is the last estimate made as the bus was due.
RECORD = """
insert into raw.stop_delays as r (service_date, trip_id, stop_sequence, route_key, direction_id,
                                  stop_id, scheduled_at, delay_s, observed_at)
select service_date, trip_id, stop_sequence, route_key, direction_id, stop_id, scheduled_at,
       delay_s, %(now)s
from t_stops
where expected_at between %(now)s - interval '3 minutes' and %(now)s + interval '90 seconds'
on conflict (service_date, trip_id, stop_sequence) do update
set delay_s = excluded.delay_s, observed_at = excluded.observed_at, n_updates = r.n_updates + 1
"""

# 3. Buses on the road: the trip has started and still has a stop ahead.
RUNNING = """
create temp table t_running on commit drop as
with started as (
  select t.trip_id, t.service_date
  from (select trip_id, service_date,
               min(delay_s) filter (where stop_sequence = 1) as first_delay_s
        from t_stops group by 1, 2) t
  cross join lateral (
    select arrival_s from gtfs.stop_times f where f.trip_id = t.trip_id
    order by stop_sequence limit 1) f
  where gtfs.sched_at(t.service_date, f.arrival_s)
        + coalesce(t.first_delay_s, 0) * interval '1 second' <= %(now)s
), next_stop as (
  select distinct on (s.trip_id, s.service_date) s.*
  from t_stops s join started using (trip_id, service_date)
  where s.expected_at >= %(now)s
  order by s.trip_id, s.service_date, s.stop_sequence
)
select n.*, e.delay_s as earlier_delay_s,
       avg(n.delay_s) over (partition by n.route_key, n.direction_id)::real as route_delay_s,
       avg(n.delay_s) over ()::real as network_delay_s
from next_stop n
left join lateral (
  select r.delay_s from raw.stop_delays r
  where r.service_date = n.service_date and r.trip_id = n.trip_id
    and r.stop_sequence < n.stop_sequence
    and r.observed_at <= %(now)s - interval '10 minutes'
  order by r.stop_sequence desc limit 1
) e on true
"""

LIVE_BUSES = """
insert into live.buses (trip_id, service_date, route_key, direction_id, headsign, next_sequence,
                        next_stop_id, n_stops, delay_s, polled_at)
select trip_id, service_date, route_key, direction_id, headsign, stop_sequence, stop_id, n_stops,
       delay_s, %(now)s
from t_running
"""

COLUMNS = """snapshot_at, service_date, trip_id, target_sequence, target_stop_id, route_key,
  direction_id, n_stops, current_sequence, current_delay_s, earlier_delay_s, route_delay_s,
  network_delay_s, feed_delay_s, horizon_min, target_scheduled_at"""

LIVE_ARRIVALS = f"""
insert into live.arrivals ({COLUMNS})
select * from (
  select %(now)s::timestamptz, s.service_date, s.trip_id, s.stop_sequence, s.stop_id, s.route_key,
         s.direction_id, s.n_stops, b.stop_sequence, b.delay_s, b.earlier_delay_s, b.route_delay_s,
         b.network_delay_s, s.delay_s,
         (extract(epoch from s.scheduled_at - %(now)s) + b.delay_s)::real / 60 as horizon_min,
         s.scheduled_at
  from t_running b
  join t_stops s on s.trip_id = b.trip_id and s.service_date = b.service_date
                and s.stop_sequence >= b.stop_sequence
) x
where horizon_min between 0 and 60
"""

# 4. For training, keep the stop closest to 5, 10, 20, 30 and 45 minutes ahead.
SNAPSHOT = f"""
insert into raw.forecast_snapshots ({COLUMNS})
select {COLUMNS} from (
  select distinct on (a.service_date, a.trip_id, h.minutes) a.*
  from live.arrivals a
  join (values (5), (10), (20), (30), (45)) h(minutes)
    on abs(a.horizon_min - h.minutes) <= 2.5
  order by a.service_date, a.trip_id, h.minutes, abs(a.horizon_min - h.minutes), a.target_sequence
) picked
on conflict do nothing
"""


def ingest(conn, feed, now, take_snapshot=True):
    """Store one poll. Returns a dict of counts. The caller commits."""
    started = time.monotonic()
    params = {"now": now, "min": MIN_DELAY_S, "max": MAX_DELAY_S}
    with conn.transaction(), conn.cursor() as cur:
        # Normally gone already (on commit drop); this covers two polls in one transaction.
        cur.execute("""drop table if exists pg_temp.t_trips, pg_temp.t_updates, pg_temp.t_stops,
                       pg_temp.t_running""")
        cur.execute("""create temp table t_trips (trip_id text, route_id text, service_date date,
                       trip_delay_s int) on commit drop""")
        cur.execute("""create temp table t_updates (trip_id text, service_date date,
                       stop_sequence int, stop_id text, state text, delay_s int, epoch bigint)
                       on commit drop""")
        with cur.copy("copy t_trips from stdin") as copy:
            for row in feed.trips:
                copy.write_row(row)
        with cur.copy("copy t_updates from stdin") as copy:
            for row in feed.updates:
                copy.write_row(row)
        cur.execute("analyze t_trips")
        cur.execute("analyze t_updates")
        known, dublin, matched = cur.execute("""
            select count(*) filter (where r.route_id is not null or t.trip_id is not null),
                   count(coalesce(r.route_key, t.route_key)), count(t.trip_id)
            from t_trips f left join gtfs.route_ids r using (route_id)
            left join gtfs.trips t using (trip_id)""").fetchone()

        cur.execute(EXPAND, params)
        cur.execute("analyze t_stops")
        stops_written = cur.execute(RECORD, params).rowcount
        running = cur.execute(RUNNING, params).rowcount
        cur.execute("delete from live.buses")
        cur.execute(LIVE_BUSES, params)
        cur.execute("truncate live.arrivals")
        cur.execute(LIVE_ARRIVALS, params)
        if take_snapshot:
            cur.execute(SNAPSHOT)
        if feed.cancelled:
            cur.executemany("""
                insert into raw.cancelled_trips (service_date, trip_id, route_key, first_seen_at)
                select %s, trip_id, route_key, %s from gtfs.trips where trip_id = %s
                on conflict do nothing""",
                [(service_date, now, trip_id) for trip_id, service_date in feed.cancelled])
        counts = dict(trips_total=len(feed.trips), trips_known_route=known, trips_dublin=dublin,
                      trips_matched=matched, trips_running=running, rejected_delays=feed.rejected,
                      stops_written=stops_written,
                      duration_ms=round((time.monotonic() - started) * 1000))
        log_poll(cur, now, ok=True, http_status=200, feed_at=feed.feed_at, **counts)
    return counts


def log_poll(cur, now, **values):
    names = ", ".join(values)
    marks = ", ".join(["%s"] * len(values))
    cur.execute(f"insert into raw.polls (polled_at, {names}) values (%s, {marks}) "
                "on conflict (polled_at) do nothing", (now, *values.values()))
