select route_key, direction_id, day_type, hour, {{ delay_summary() }}
from {{ ref('fct_stop_delay') }}
where service_date > current_date - {{ var('window_days') }}
group by route_key, direction_id, day_type, hour
