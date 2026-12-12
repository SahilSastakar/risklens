-- Generated from metrics/metrics.yml by scripts/gen_metrics.py. Do not edit.
-- Grain: one row per event_date and region

{{ config(materialized='table') }}

select
    event_date,
    region,
    cast(count(*) as bigint) as payments,
    cast(round(sum(amount), 2) as double) as total_amount,
    cast(avg(case when decision = 'approve' then 1.0 else 0.0 end) as double) as approval_rate,
    cast(avg(case when decision = 'step_up' then 1.0 else 0.0 end) as double) as step_up_rate,
    cast(avg(case when decision = 'decline' then 1.0 else 0.0 end) as double) as decline_rate,
    cast(avg(case when is_confirmed_fraud then 1.0 else 0.0 end) as double) as fraud_rate,
    cast(sum(case when decision <> 'approve' and not is_confirmed_fraud then 1.0 else 0.0 end) / nullif(sum(case when not is_confirmed_fraud then 1.0 else 0.0 end), 0) as double) as false_positive_rate,
    cast(sum(case when decision = 'step_up' then 1 else 0 end) as bigint) as review_queue_size,
    cast(avg(case when degraded then 1.0 else 0.0 end) as double) as degraded_rate,
    cast(round(avg(latency_ms), 2) as double) as avg_latency_ms,
    cast(round(sum(case when is_confirmed_fraud and decision <> 'approve' then amount else 0 end), 2) as double) as loss_amount_prevented
from {{ ref('fct_decisions') }}
group by event_date, region
