-- A training row must describe a stop that was still ahead of the bus.
select * from {{ ref('fct_forecast') }}
where target_sequence < current_sequence or horizon_min < 0
