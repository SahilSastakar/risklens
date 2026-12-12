-- Grain: one row per transaction_id

{{config(materialized='table')}}

select
    transaction_id,
    account_id,
    merchant_id,
    merchant_category,
    region,
    channel,
    amount,
    decision,
    degraded,
    latency_ms,
    event_time,
    cast(event_time as date) as event_date
from {{ source('silver','decisions') }}
