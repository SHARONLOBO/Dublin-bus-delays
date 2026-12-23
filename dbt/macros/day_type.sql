{# weekday / saturday / sunday, with public holidays counted as sundays #}
{% macro day_type(date_column, holiday_column) -%}
case when {{ holiday_column }} is not null or extract(isodow from {{ date_column }}) = 7 then 'sunday'
     when extract(isodow from {{ date_column }}) = 6 then 'saturday'
     else 'weekday' end
{%- endmacro %}

{% macro punctuality(delay_column) -%}
case when {{ delay_column }} < {{ var('early_seconds') }} then 'early'
     when {{ delay_column }} >= {{ var('late_seconds') }} then 'late'
     else 'on_time' end
{%- endmacro %}

{% macro delay_summary() -%}
count(*) as observations,
count(distinct (service_date, trip_id)) as trips,
round(avg(delay_s) / 60.0, 2)::float as mean_delay_min,
round((percentile_cont(0.5) within group (order by delay_s) / 60)::numeric, 2)::float as median_delay_min,
round((percentile_cont(0.9) within group (order by delay_s) / 60)::numeric, 2)::float as p90_delay_min,
round(100.0 * avg((punctuality = 'on_time')::int), 1)::float as pct_on_time,
round(100.0 * avg((punctuality = 'late')::int), 1)::float as pct_late,
round(100.0 * avg((punctuality = 'early')::int), 1)::float as pct_early
{%- endmacro %}
