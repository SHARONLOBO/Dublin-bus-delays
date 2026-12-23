select route_key, operator, route_short_name, route_long_name from {{ source('gtfs', 'routes') }}
