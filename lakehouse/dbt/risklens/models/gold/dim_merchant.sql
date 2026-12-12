-- Grain: one row per merchant_id
-- The category is the most common one seen: each load run generated its own merchant list.

{{ config(materialized='table') }}

select
    merchant_id,
    mode(merchant_category) as main_category,
    count(*) as payments,
    min(event_time) as first_seen_at,
    max(event_time) as last_seen_at
from {{ ref('fct_decisions') }}
group by merchant_id
