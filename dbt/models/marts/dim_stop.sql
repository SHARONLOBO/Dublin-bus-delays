select stop_id, stop_code, stop_name, lat, lon from {{ source('gtfs', 'stops') }}
