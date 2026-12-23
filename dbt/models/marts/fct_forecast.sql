-- Training data: what was known at snapshot_at, joined to what then happened.
{{ config(
    materialized='incremental',
    unique_key=['snapshot_at', 'service_date', 'trip_id', 'target_sequence'],
    incremental_strategy='delete+insert',
    full_refresh=false,
    indexes=[
      {'columns': ['snapshot_at', 'service_date', 'trip_id', 'target_sequence'], 'unique': true}
    ]
) }}

select
    s.snapshot_at, s.service_date, s.trip_id, s.route_key, s.direction_id, s.n_stops,
    s.current_sequence, s.target_sequence, s.target_stop_id, s.horizon_min, s.current_delay_s,
    s.earlier_delay_s, s.route_delay_s, s.network_delay_s, s.feed_delay_s,
    d.delay_s as actual_delay_s
from {{ ref('stg_forecast_snapshots') }} s
join {{ ref('stg_stop_delays') }} d
  on d.service_date = s.service_date and d.trip_id = s.trip_id and d.stop_sequence = s.target_sequence
-- The outcome must have been seen after the snapshot was taken.
where d.observed_at > s.snapshot_at
{% if is_incremental() %}
-- A bus can arrive well after it was forecast, so look back a few hours.
  and s.snapshot_at > (select coalesce(max(snapshot_at), '-infinity') - interval '4 hours' from {{ this }})
{% endif %}
