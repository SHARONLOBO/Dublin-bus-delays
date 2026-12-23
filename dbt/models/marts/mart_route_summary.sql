with delays as (
    select route_key, {{ delay_summary() }}
    from {{ ref('fct_stop_delay') }}
    where service_date > current_date - {{ var('window_days') }}
    group by route_key
), cancelled as (
    select route_key, count(*) as cancelled_trips
    from {{ source('raw', 'cancelled_trips') }}
    where service_date > current_date - {{ var('window_days') }}
    group by route_key
)
select r.route_key, r.operator, r.route_short_name, r.route_long_name,
       d.observations, d.trips, d.mean_delay_min, d.median_delay_min, d.p90_delay_min,
       d.pct_on_time, d.pct_late, d.pct_early,
       coalesce(c.cancelled_trips, 0) as cancelled_trips,
       d.trips >= 30 as enough_data
from delays d
join {{ ref('dim_route') }} r using (route_key)
left join cancelled c using (route_key)
