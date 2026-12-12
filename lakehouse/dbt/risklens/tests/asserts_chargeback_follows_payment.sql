select transaction_id from {{ ref('fct_decisions') }} where chargeback_at <= event_time
