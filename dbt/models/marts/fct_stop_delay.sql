-- One row per bus per stop. This is the permanent history: raw rows are deleted
-- after RAW_RETENTION_DAYS, so a full refresh is blocked to protect it.
{{ config(
    materialized='incremental',
    unique_key=['service_date', 'trip_id', 'stop_sequence'],
    incremental_strategy='delete+insert',
    full_refresh=false,
    indexes=[
      {'columns': ['service_date', 'trip_id', 'stop_sequence'], 'unique': true},
      {'columns': ['route_key', 'service_date']},
      {'columns': ['observed_at'], 'type': 'brin'}
    ]
) }}

select
    d.service_date, d.trip_id, d.stop_sequence, d.route_key, d.direction_id, d.stop_id,
    d.scheduled_at, d.observed_at, d.delay_s,
    extract(hour from d.scheduled_local)::smallint as hour,
    {{ day_type('d.service_date', 'h.holiday_date') }} as day_type,
    {{ punctuality('d.delay_s') }} as punctuality
from {{ ref('stg_stop_delays') }} d
left join {{ ref('irish_public_holidays') }} h on h.holiday_date = d.service_date
{% if is_incremental() %}
-- Two hours of overlap picks up rows that changed after the previous run.
where d.observed_at > (select coalesce(max(observed_at), '-infinity') - interval '2 hours' from {{ this }})
{% endif %}
