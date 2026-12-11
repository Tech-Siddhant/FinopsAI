-- =============================================================================
-- File:        sql/02_views.sql
-- Project:     FinOpsAI — FinTech SaaS Support & Dispute Copilot Analytics
-- Purpose:     Core PostgreSQL analytical views powering Python & Power BI
-- Governance:  Allocated Support Revenue = 20% of monthly_subscription_usd
--              Session outcomes rolled up via BOOL_OR() to prevent fan-out
-- Views:       1. vw_finops_monthly
--              2. vw_routing_arbitrage
--              3. vw_merchant_margin
--              4. vw_latency_dropoff
-- =============================================================================

CREATE OR REPLACE VIEW vw_finops_monthly AS
with session_rollup as (
select d.month,
f.session_id,
bool_or(f.escalated_to_human) as session_escalated,
bool_or(f.user_abandoned) as session_abandoned
from fact_llm_requests f join dim_date d
on f.date_id = d.date_id
group by d.month, f.session_id
),
session_monthly as (
select month,
count (*) as total_sessions,
round (100.0 * count (*) filter (where not session_escalated and not session_abandoned)/nullif(count (*), 0),2) 
as deflection_rate_pct
FROM session_rollup
    GROUP BY month
),
request_monthly as (
select d.month,
count(f.request_id) as total_requests,
round(sum(f.api_cost_usd),2) as total_api_cost_usd,
ROUND(
100.0 * COUNT(*) FILTER (WHERE f.latency_ms <= 3500)/ NULLIF(COUNT(*) FILTER (WHERE f.latency_ms IS NOT NULL), 0),2) 
AS latency_sla_pct,
round((percentile_cont(0.50) within group (order by f.latency_ms))::numeric, 1) as p50_latency_ms,
round((percentile_cont(0.95) within group (order by f.latency_ms))::numeric, 1) as p95_latency_ms,
round((percentile_cont(0.99) within group (order by f.latency_ms))::numeric, 1) as p99_latency_ms,
round(100.0 * count(*) filter (where i.risk_level = 'High' and f.compliance_flag)/ 
nullif(count(*) filter (where i.risk_level = 'High'), 0),2) as high_risk_compliance_rate_pct
from fact_llm_requests f
join dim_date d on f.date_id = d.date_id
join dim_intents i on f.intent_id = i.intent_id
group by d.month
)
SELECT
    r.month,
    r.total_requests,
    s.total_sessions,
    r.total_api_cost_usd,
    s.deflection_rate_pct,
    r.latency_sla_pct,
    r.p50_latency_ms,
    r.p95_latency_ms,
    r.p99_latency_ms,
    r.high_risk_compliance_rate_pct
FROM request_monthly r
JOIN session_monthly s ON r.month = s.month
ORDER BY r.month;
select * from vw_finops_monthly

-- -----------------------------------------------------------------------------
-- View 2: vw_routing_arbitrage
-- Purpose: Quantify Frontier vs. Small/Mid spend and compliance risk by workflow
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW vw_routing_arbitrage AS
select i.intent_name,
i.risk_level,
i.routing_eligible,
m.tier as model_tier,
count(f.request_id) as request_count,
round (100.0 * count(*) / sum(count(*)) over (partition by i.intent_name),2) as pct_of_intent_requests,
round (sum(f.api_cost_usd),2) as total_api_cost_usd,
round (100.0 * count(*) filter (where f.compliance_flag = true)/ nullif(count(*),0),2) as compliance_flag_rate_pct
from fact_llm_requests f
join dim_models m on f.model_id = m.model_id
join dim_intents i on f.intent_id = i.intent_id
GROUP BY i.intent_name, i.risk_level, i.routing_eligible, m.tier
order by total_api_cost_usd DESC

select * from vw_routing_arbitrage;

-- -----------------------------------------------------------------------------
-- View 3: vw_merchant_margin
-- Purpose: Net AI Support Margin % per merchant/month (20% support rev rule)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW vw_merchant_margin AS
with request_costs as (
select d.month,
f.merchant_id,
count (f.request_id) as total_requests,
round (sum (f.api_cost_usd), 2) as ai_api_cost_usd
from fact_llm_requests f join dim_date d
on f.date_id = d.date_id
group by d.month, f.merchant_id
),
session_rollup as (
select d.month, 
f.merchant_id, 
f.session_id, 
i.human_ticket_cost_usd,
BOOL_OR(f.escalated_to_human) AS was_escalated
FROM fact_llm_requests f
JOIN dim_date d ON f.date_id = d.date_id
JOIN dim_intents i ON f.intent_id = i.intent_id
group by d.month, f.merchant_id, f.session_id, i.human_ticket_cost_usd
),
human_costs as (
select 
month,
merchant_id,
sum(case when was_escalated THEN human_ticket_cost_usd
else 0 end) as human_ticket_cost_usd
from session_rollup
group by month, merchant_id
)
select r.month, 
m.merchant_id, 
m.plan_tier, 
m.region, 
m.monthly_subscription_usd,
ROUND(m.monthly_subscription_usd * 0.20, 2) as allocated_support_rev_usd,
r.total_requests,
r.ai_api_cost_usd,
h.human_ticket_cost_usd,
ROUND((m.monthly_subscription_usd * 0.20) - (r.ai_api_cost_usd + h.human_ticket_cost_usd), 2) AS net_support_margin_usd,
ROUND(100.0 * ((m.monthly_subscription_usd * 0.20) - (r.ai_api_cost_usd + h.human_ticket_cost_usd)) /
NULLIF(m.monthly_subscription_usd * 0.20, 0), 2) AS net_support_margin_pct
from request_costs r 
JOIN human_costs h ON r.merchant_id = h.merchant_id AND r.month = h.month
join dim_merchants m on r.merchant_id = m.merchant_id
order by net_support_margin_pct asc;

select * from vw_merchant_margin;

-- -----------------------------------------------------------------------------
-- View 4: vw_latency_dropoff
-- Purpose: Pinpoint the exact latency threshold where user abandonment spikes
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW vw_latency_dropoff AS
select 
case
when latency_ms < 2000 then 1
    when latency_ms <= 3500 then 2
    when latency_ms <= 4500 then 3
    when latency_ms <= 6000 then 4
    else 5
end as bucket_order,
case
        when latency_ms < 2000 then '< 2000ms'
        when latency_ms <= 3500 then '2000 - 3500ms'
        when latency_ms <= 4500 then '3500 - 4500ms'
        when latency_ms <= 6000 then '4500 - 6000ms'
        else '> 6000ms'
    end as latency_bucket,
count(*) as request_count,
count(*) filter (where user_abandoned) as abandoned_requests,
round (100.0 * count(*) filter (where user_abandoned=TRUE)/ nullif(count(*),0),2) as abandonment_rate_pct,
round (avg(latency_ms),1) as avg_latency_ms
from fact_llm_requests where latency_ms is not null
group by bucket_order, latency_bucket
order by bucket_order asc;

select * from vw_latency_dropoff;











