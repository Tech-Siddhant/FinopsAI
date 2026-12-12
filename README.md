# FinOpsAI

> Cost, quality, and compliance analytics for a B2B FinTech AI support copilot—built with PostgreSQL, Python, and Power BI.  
> *50-Query Gemini Benchmark • Audited 302.4k ETL • PostgreSQL Star Schema • 4 Analytical Views • Hypothesis Testing (`scipy` / `statsmodels`) • 3-Page Power BI What-If Simulator*

---

## Why I Built This

Most entry-level AI analytics projects stop at "Chat with your CSV" wrappers or generic dashboards that ignore unit economics. In production, FinTech and SaaS teams running AI support copilots run into much harder operational problems: API bills creeping up because simple questions hit expensive models, prompt updates quietly hurting accuracy on regulated workflows, and small pockets of power users wiping out tier margins.

I built **FinOpsAI** to model and audit those exact trade-offs across **300,000 cleaned LLM requests** spanning six months (`2026-06-01` to `2026-11-30`) on a B2B payments platform. Everything runs locally on Linux (PostgreSQL + Python `.venv`) and Windows Power BI Desktop with zero paid cloud services.

---

## What the Data Showed

* **65% of low-risk `Account_FAQ` traffic is over-routed to Frontier models.** Simple questions like password resets and payout schedules (`routing_eligible = TRUE`) regularly hit `gpt-4o` and `claude-sonnet-4.6` instead of Small models (`gemini-3.6-flash`, `claude-haiku-5.5`). Shifting those requests via the What-If simulator unlocks direct annual API savings without touching compliance-sensitive workflows.
* **`Prompt_v2.3` saves tokens and latency, but fails the compliance bar on `Dispute_Chargeback`.** In the A/B window starting `2026-09-01`, `Prompt_v2.3` cut token usage (~18%) and improved response speed (~15%), yet caused a statistically significant jump in `compliance_flag` errors on chargeback disputes (`two-proportion z-test`, `p < 0.05`). **Decision:** Roll back `Prompt_v2.3` on `Dispute_Chargeback` and `KYC_Verification`.
* **Net AI Support Margin sits at `-365.25%` despite a `71.51%` deflection rate.** Using a fixed **20% Allocated Support Revenue** rule across 500 merchants, human escalation tickets (`$4.50–$22.00`) and ~4% of `$29/mo` Starter merchants triggering multi-turn `API_Integration` retry loops push total support costs well past the `$5.80/mo` Starter support budget.
* **User abandonment stays flat under `3.5s` and spikes past `4.5s`.** Grouping valid requests into five latency buckets (`vw_latency_dropoff`) shows abandonment hovering near `~6%` below `3,500 ms` before climbing sharply after `4,500 ms`—giving engineering a concrete P95 alert threshold.
* **100% of raw telemetry defects were caught before hitting the fact table.** Raw logs (`302,400` rows) land in an unindexed staging table first (`stg_llm_requests`), where `scripts/03_etl_load.py` logs and resolves every anomaly in `data_quality_log` before foreign-key enforcement.

---

## Data Quality Audit (`data_quality_log`)

Rather than cleaning silently in pandas, every defect found between staging and the star schema is recorded in PostgreSQL:

| `log_id` | `check_name` | `rows_flagged` | `severity` | How It Was Handled |
| :---: | :--- | :---: | :---: | :--- |
| 1 | `duplicate_request_id` | 2,400 | `WARNING` | Deduplicated with `DISTINCT ON (request_id)` |
| 2 | `null_latency_504_timeout` | 1,509 | `INFO` | Kept `NULL`; excluded from valid SLA & `PERCENTILE_CONT` denominators |
| 3 | `unmapped_model_id` | 607 | `ERROR` | Mapped retired `mdl_deprecated_v1` to `mdl_mid_4o_mini` via `COALESCE` |

---

## Power BI Dashboard

The workbook (`powerbi/finops-ai.pbix`) connects to the exported star schema and views, with custom DAX measures (`ADDCOLUMNS(VALUES(...))` session rollups and `PERCENTILEX.INC`) reconciled to the cent against PostgreSQL.

### 1. Executive FinOps Overview
Monthly API spend vs. session deflection (`71.51%`), Net AI Support Margin (`-365.25%`) by plan tier, and spend split across workflows and model tiers.

<img src="powerbi/screenshots/page1.png" alt="Executive FinOps Overview" width="100%" />

### 2. Quality & Prompt Regression Audit
Post-`2026-09-01` A/B matrix comparing `Prompt_v2.2` vs. `Prompt_v2.3`, latency bucket abandonment (`vw_latency_dropoff`), `P50`/`P95`/`P99` trends against the `3,500 ms` SLA, and the live `data_quality_log` audit table.

<img src="powerbi/screenshots/page2.png" alt="Quality & Prompt Regression Audit" width="100%" />

### 3. What-If Model Routing Simulator
Interactive `FAQ Routing %` parameter slider (`0%`–`100%`) recalculating current vs. simulated Frontier spend and annualized savings in real time, paired with a table of negative-margin Starter merchants.

<img src="powerbi/screenshots/page3.png" alt="What-If Model Routing Simulator" width="100%" />

---

## Architecture & Data Model

### System Architecture

```mermaid
flowchart LR
    A["00_micro_benchmark.py<br/>50 Gemini Flash Calls"] --> B["02_generate_data.py<br/>302.4k Logs + 1.5% Dirt"]
    B --> C[("stg_llm_requests<br/>Unindexed Staging")]
    C --> D["03_etl_load.py<br/>Deduplicate + Audit"]
    D --> E[("data_quality_log<br/>3 Checks Logged")]
    D --> F[("PostgreSQL Star Schema<br/>300k Fact + 5 Dims")]
    F --> G["02_views.sql<br/>4 Analytical Views"]
    F --> H["01_statistical_audit.ipynb<br/>Z-Test + Mann-Whitney U"]
    G --> I["powerbi/finops-ai.pbix<br/>3-Page What-If Simulator"]
```

### PostgreSQL Star Schema (`sql/01_schema.sql`)
* `fact_llm_requests` (`300,000` rows) — one row per API request inside a multi-turn session, with foreign keys to all five dimensions and indexes on `session_id`, `date_id`, `merchant_id`, `model_id`, `prompt_id`, and `intent_id`.
* `dim_models` (`6` rows) — late-2026 public API pricing (`gpt-4o`, `claude-sonnet-4.6`, `gemini-2.5-pro`, `gpt-4o-mini`, `gemini-3.6-flash`, `claude-haiku-5.5`).
* `dim_prompts` (`2` rows) — `Prompt_v2.2` (`Control`) and `Prompt_v2.3` (`Treatment`).
* `dim_intents` (`5` rows) — `Account_FAQ`, `API_Integration`, `Billing_Invoice`, `KYC_Verification`, and `Dispute_Chargeback`.
* `dim_merchants` (`500` rows) — `Starter` (`$29/mo`), `Growth` (`$149/mo`), and `Enterprise` (`$499/mo`).
* `dim_date` (`183` rows) — daily calendar with weekend and peak-billing flags.
* `stg_llm_requests` & `data_quality_log` — unindexed staging table and audit trail.

### Analytical Views (`sql/02_views.sql`)
1. **`vw_finops_monthly`** — Separates session-level `BOOL_OR` rollups from request-level cost and `PERCENTILE_CONT` (`P50`/`P95`/`P99`) math so multi-turn chats never double-count deflection.
2. **`vw_routing_arbitrage`** — Uses `SUM(COUNT(*)) OVER (PARTITION BY intent_name)` to compare volume share, cost per 1k requests, and compliance rate by model tier.
3. **`vw_merchant_margin`** — Computes merchant-month Net AI Support Margin % using the locked 20% support-revenue allocation and session-level human escalation costs.
4. **`vw_latency_dropoff`** — Buckets non-null response times into five ordered bands to isolate the `4.5s` abandonment cliff.

### Statistical Audit (`notebooks/01_statistical_audit.ipynb`)
* **Two-proportion z-test + Wilson 95% CI + Power check (`statsmodels`):** Verifies whether `Prompt_v2.3`'s compliance-flag spike on `Dispute_Chargeback` is statistically real and adequately powered.
* **Mann-Whitney U test (`scipy.stats`):** Compares skewed token lengths and heavy-tailed latency distributions without assuming normality.
* **Rolling 14-day z-score anomaly check:** Flags abnormal daily API spend spikes (`|z| > 2.0`).

---

## Project Layout

```text
finops-ai/
├── docs/
│   ├── ADRs.md                        # Schema grain, calibration & 20% margin decisions
│   └── INTERVIEW_PITCHES.md           # 60s Banking vs. SaaS walkthroughs
├── notebooks/
│   └── 01_statistical_audit.ipynb     # Z-tests, Mann-Whitney U, power & cost anomalies
├── powerbi/
│   ├── screenshots/                   # page1.png, page2.png, page3.png
│   └── finops-ai.pbix                 # 3-page Power BI report + What-If simulator
├── scripts/
│   ├── 00_micro_benchmark.py          # 50-query Gemini Flash empirical calibration
│   ├── 02_generate_data.py            # 302.4k calibrated generator + late-2026 pricing
│   └── 03_etl_load.py                 # Staging-to-warehouse audited ETL
├── sql/
│   ├── 01_schema.sql                  # Star schema, staging table, and audit log
│   └── 02_views.sql                   # 4 analytical views
├── .gitignore
└── README.md
```

---

## How to Reproduce

```bash
git clone [https://github.com/Tech-Siddhant/FinOpsAI.git](https://github.com/Tech-Siddhant/FinOpsAI.git)
cd FinOpsAI
python3 -m venv .venv
source .venv/bin/activate
pip install google-genai pandas numpy psycopg2-binary python-dotenv scipy statsmodels jupyter ipykernel

# 1. Create the PostgreSQL database and schema
createdb finops_ai
psql -d finops_ai -f sql/01_schema.sql

# 2. (Optional) Re-run the 50-query Gemini micro-benchmark with GEMINI_API_KEY in .env
# python scripts/00_micro_benchmark.py

# 3. Generate calibrated logs and run the audited ETL
python scripts/02_generate_data.py
python scripts/03_etl_load.py

# 4. Build the 4 analytical views and open the statistical audit notebook
psql -d finops_ai -f sql/02_views.sql
jupyter notebook notebooks/01_statistical_audit.ipynb
```

Open `powerbi/finops-ai.pbix` in Power BI Desktop (Windows) to explore the dashboard and What-If slider. Design rationales are documented in [`docs/ADRs.md`](docs/ADRs.md).

---

## Limitations

* **Calibrated simulation, not live production logs.** No FinTech company publishes internal LLM billing, prompt A/B regressions, and merchant-tier support margins; the 300,000 rows are a calibrated simulation anchored to a 50-query Gemini Flash micro-benchmark and late-2026 public API pricing.
* **Margin sensitivity to support allocation.** Net AI Support Margin depends directly on the fixed 20% `monthly_subscription_usd` allocation; changing that policy shifts absolute margin percentages proportionally across all tiers.