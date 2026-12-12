with m as (select sum(payments) as n from {{ ref('daily_risk_metrics') }}),
     f as (select count(*) as n from {{ ref('fct_decisions') }})
select m.n, f.n from m cross join f where m.n <> f.n
