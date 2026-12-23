select * from {{ ref('fct_stop_delay') }} where delay_s not between -1800 and 7200
