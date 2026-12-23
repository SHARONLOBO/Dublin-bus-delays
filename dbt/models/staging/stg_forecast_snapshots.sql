select * from {{ source('raw', 'forecast_snapshots') }}
