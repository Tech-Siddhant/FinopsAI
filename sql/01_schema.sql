-- FinOpsAI PostgreSQL Star Schema + Staging & Audit Tables

DROP TABLE IF EXISTS fact_llm_requests CASCADE;
DROP TABLE IF EXISTS stg_llm_requests CASCADE;
DROP TABLE IF EXISTS data_quality_log CASCADE;
DROP TABLE IF EXISTS dim_models CASCADE;
DROP TABLE IF EXISTS dim_prompts CASCADE;
DROP TABLE IF EXISTS dim_intents CASCADE;
DROP TABLE IF EXISTS dim_merchants CASCADE;
DROP TABLE IF EXISTS dim_date CASCADE;

-- 1. Dimension Tables
CREATE TABLE dim_models (
    model_id VARCHAR(50) PRIMARY KEY,
    provider VARCHAR(50) NOT NULL,
    model_name VARCHAR(100) NOT NULL,
    tier VARCHAR(20) NOT NULL CHECK (tier IN ('Frontier', 'Mid', 'Small')),
    input_cost_per_1m NUMERIC(10, 4) NOT NULL CHECK (input_cost_per_1m >= 0),
    cached_input_cost_per_1m NUMERIC(10, 4) NOT NULL CHECK (cached_input_cost_per_1m >= 0),
    output_cost_per_1m NUMERIC(10, 4) NOT NULL CHECK (output_cost_per_1m >= 0)
);

CREATE TABLE dim_prompts (
    prompt_id VARCHAR(50) PRIMARY KEY,
    prompt_version VARCHAR(50) NOT NULL,
    release_date DATE NOT NULL,
    experiment_group VARCHAR(20) NOT NULL CHECK (experiment_group IN ('Control', 'Treatment')),
    system_prompt_tokens INTEGER NOT NULL CHECK (system_prompt_tokens > 0)
);

CREATE TABLE dim_intents (
    intent_id VARCHAR(50) PRIMARY KEY,
    intent_name VARCHAR(50) UNIQUE NOT NULL,
    risk_level VARCHAR(20) NOT NULL CHECK (risk_level IN ('Low', 'Medium', 'High')),
    routing_eligible BOOLEAN NOT NULL,
    human_ticket_cost_usd NUMERIC(8, 2) NOT NULL CHECK (human_ticket_cost_usd >= 0)
);

CREATE TABLE dim_merchants (
    merchant_id VARCHAR(50) PRIMARY KEY,
    plan_tier VARCHAR(20) NOT NULL CHECK (plan_tier IN ('Starter', 'Growth', 'Enterprise')),
    monthly_subscription_usd NUMERIC(10, 2) NOT NULL CHECK (monthly_subscription_usd > 0),
    signup_date DATE NOT NULL,
    region VARCHAR(50) NOT NULL
);

CREATE TABLE dim_date (
    date_id INTEGER PRIMARY KEY,
    full_date DATE UNIQUE NOT NULL,
    week_start DATE NOT NULL,
    month VARCHAR(7) NOT NULL,
    is_weekend BOOLEAN NOT NULL,
    is_peak_billing_day BOOLEAN NOT NULL
);

-- 2. Fact Table (Foreign-Key Enforced)
CREATE TABLE fact_llm_requests (
    request_id VARCHAR(64) PRIMARY KEY,
    session_id VARCHAR(64) NOT NULL,
    turn_number INTEGER NOT NULL CHECK (turn_number >= 1),
    date_id INTEGER NOT NULL REFERENCES dim_date(date_id),
    merchant_id VARCHAR(50) NOT NULL REFERENCES dim_merchants(merchant_id),
    model_id VARCHAR(50) NOT NULL REFERENCES dim_models(model_id),
    prompt_id VARCHAR(50) NOT NULL REFERENCES dim_prompts(prompt_id),
    intent_id VARCHAR(50) NOT NULL REFERENCES dim_intents(intent_id),
    input_tokens INTEGER NOT NULL CHECK (input_tokens >= 0),
    cached_tokens INTEGER NOT NULL CHECK (cached_tokens >= 0 AND cached_tokens <= input_tokens),
    output_tokens INTEGER NOT NULL CHECK (output_tokens >= 0),
    latency_ms NUMERIC(10, 2) CHECK (latency_ms IS NULL OR latency_ms >= 0),
    status_code INTEGER NOT NULL,
    escalated_to_human BOOLEAN NOT NULL,
    user_abandoned BOOLEAN NOT NULL,
    compliance_flag BOOLEAN NOT NULL,
    api_cost_usd NUMERIC(12, 6) NOT NULL CHECK (api_cost_usd >= 0)
);

-- Indexes for analytical views and Power BI queries
CREATE INDEX idx_fact_session ON fact_llm_requests(session_id);
CREATE INDEX idx_fact_date ON fact_llm_requests(date_id);
CREATE INDEX idx_fact_merchant ON fact_llm_requests(merchant_id);
CREATE INDEX idx_fact_model ON fact_llm_requests(model_id);
CREATE INDEX idx_fact_prompt ON fact_llm_requests(prompt_id);
CREATE INDEX idx_fact_intent ON fact_llm_requests(intent_id);

-- 3. Unindexed Staging Table (Raw Messy Telemetry)
CREATE TABLE stg_llm_requests (
    request_id VARCHAR(64),
    session_id VARCHAR(64),
    turn_number INTEGER,
    date_id INTEGER,
    merchant_id VARCHAR(50),
    model_id VARCHAR(50),
    prompt_id VARCHAR(50),
    intent_id VARCHAR(50),
    input_tokens INTEGER,
    cached_tokens INTEGER,
    output_tokens INTEGER,
    latency_ms NUMERIC(10, 2),
    status_code INTEGER,
    escalated_to_human BOOLEAN,
    user_abandoned BOOLEAN,
    compliance_flag BOOLEAN,
    api_cost_usd NUMERIC(12, 6)
);

-- 4. Data Quality Audit Log
CREATE TABLE data_quality_log (
    log_id SERIAL PRIMARY KEY,
    check_name VARCHAR(100) NOT NULL,
    rows_flagged INTEGER NOT NULL,
    severity VARCHAR(20) NOT NULL CHECK (severity IN ('INFO', 'WARNING', 'ERROR', 'CRITICAL')),
    checked_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);