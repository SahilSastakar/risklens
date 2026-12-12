select transaction_id from {{ ref('fct_decisions') }} where amount <= 0
