-- Grain: one row per account_id

{{ config(materialized='table') }}

select
    account_id,
    mode(region) as home_region,
    count(*) as payments,
    cast(round(sum(amount), 2) as double) as total_amount,
    min(event_time) as first_seen_at,
    max(event_time) as last_seen_at
from {{ ref('fct_decisions') }}
group by account_id
