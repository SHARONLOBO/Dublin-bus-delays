select service_date, {{ delay_summary() }}
from {{ ref('fct_stop_delay') }}
where service_date > current_date - {{ var('window_days') }}
group by service_date
