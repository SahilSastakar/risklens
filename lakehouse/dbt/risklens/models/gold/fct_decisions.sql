-- Grain: one row per transaction_id

{{ config(materialized='table') }}

select
    d.transaction_id,
    d.account_id,
    d.merchant_id,
    d.merchant_category,
    d.region,
    d.channel,
    d.amount,
    d.decision,
    d.degraded,
    d.latency_ms,
    d.event_time,
    cast(d.event_time as date) as event_date,
    c.transaction_id is not null as is_confirmed_fraud,
    cast(c.confirmed_at as timestamp) as chargeback_at
from {{ source('silver', 'decisions') }} as d
left join {{ ref('chargebacks') }} as c
    on d.transaction_id = c.transaction_id
