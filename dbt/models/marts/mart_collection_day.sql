-- How complete was each day of collection?
select (polled_at at time zone 'Europe/Dublin')::date as day,
       count(*) filter (where ok) as good_polls,
       count(*) filter (where not ok) as failed_polls,
       round(sum(trips_matched) * 100.0 / nullif(sum(trips_dublin), 0), 1)::float as pct_matched,
       sum(stops_written) as stops_written,
       sum(rejected_delays) as rejected_delays
from {{ source('raw', 'polls') }}
group by 1
