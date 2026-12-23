select s.stop_id, s.stop_code, s.stop_name, s.lat, s.lon, {{ delay_summary() }}
from {{ ref('fct_stop_delay') }} f
join {{ ref('dim_stop') }} s using (stop_id)
where service_date > current_date - {{ var('window_days') }}
group by 1, 2, 3, 4, 5
