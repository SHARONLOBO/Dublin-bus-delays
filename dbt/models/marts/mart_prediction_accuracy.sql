-- Live predictions checked against what happened, next to two simple baselines.
with scored as (
    select (p.snapshot_at at time zone 'Europe/Dublin')::date as day,
           case when p.horizon_min < 15 then 10 when p.horizon_min < 25 then 20 else 30 end as minutes_ahead,
           abs(d.delay_s - p.p50_s) as model_error,
           abs(d.delay_s - p.current_delay_s) as no_change_error,
           abs(d.delay_s - p.feed_delay_s) as feed_error,
           (d.delay_s between p.p10_s and p.p90_s)::int as in_range
    from {{ source('ml', 'prediction_log') }} p
    join {{ ref('stg_stop_delays') }} d
      on d.service_date = p.service_date and d.trip_id = p.trip_id
     and d.stop_sequence = p.target_sequence and d.observed_at > p.snapshot_at
)
select day, minutes_ahead, count(*) as predictions,
       round(avg(model_error)::numeric, 1)::float as model_mae_s,
       round(avg(no_change_error)::numeric, 1)::float as no_change_mae_s,
       round(avg(feed_error)::numeric, 1)::float as feed_mae_s,
       round(100 * avg(in_range), 1)::float as pct_in_range
from scored
group by 1, 2
