
{{ config(materialized='table') }}

select
    event_date,
    region,
    count(*) as payments,
    round(sum(amount),2) as total_amount,
    avg(case when decision = 'approve' then 1 else 0 end) as approval_rate,
    avg(case when decision = 'step_up' then 1 else 0 end) as step_up_rate,
    avg(case when decision = 'decline' then 1 else 0 end) as decline_rate,
    avg(case when degraded then 1 else 0 end) as degraded_rate,
    round(avg(latency_ms),2) as avg_latency_ms

from {{ ref('fct_decisions') }}
group by event_date, region



