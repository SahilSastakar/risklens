-- A singular test fails if it returns any row.
with s as (select count(*) as n from {{ source('silver', 'decisions') }}),
     g as (select count(*) as n from {{ ref('fct_decisions') }})
select s.n as silver_rows, g.n as gold_rows
from s cross join g
where s.n <> g.n