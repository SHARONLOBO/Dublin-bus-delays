select
    service_date, trip_id, stop_sequence, route_key, direction_id, stop_id, scheduled_at,
    delay_s, observed_at, n_updates,
    scheduled_at at time zone 'Europe/Dublin' as scheduled_local
from {{ source('raw', 'stop_delays') }}
-- Leave out stops the bus may not have reached yet.
where observed_at < now() - interval '5 minutes'
