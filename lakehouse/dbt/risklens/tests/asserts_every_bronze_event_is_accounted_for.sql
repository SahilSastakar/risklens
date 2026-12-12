-- Every payment in bronze must be in silver or in quarantine.
with bronze as (
    select distinct get_json_object(raw_json, '$.transaction.transaction_id') as transaction_id
    from {{ source('bronze', 'decisions_raw') }}
),
quarantined as (
    select distinct get_json_object(raw_json, '$.transaction.transaction_id') as transaction_id
    from {{ source('silver', 'decisions_quarantine') }}
)
select b.transaction_id
from bronze as b
left anti join {{ source('silver', 'decisions') }} as s on b.transaction_id = s.transaction_id
left anti join quarantined as q on b.transaction_id = q.transaction_id
where b.transaction_id is not null
