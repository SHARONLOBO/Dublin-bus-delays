select * from {{ ref('mart_route_summary') }}
where abs(pct_on_time + pct_late + pct_early - 100) > 0.3
