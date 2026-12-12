select event_date, region
from {{ ref('daily_risk_metrics') }}
where approval_rate + step_up_rate + decline_rate not between 0.999 and 1.001
   or fraud_rate not between 0 and 1
   or false_positive_rate not between 0 and 1
