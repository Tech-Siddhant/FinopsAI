import os
from pathlib import Path

import psycopg2
from dotenv import load_dotenv

load_dotenv()


def get_conn():
    return psycopg2.connect(dbname="finops_ai")


def copy_csv(cur, table_name: str, csv_path: Path) -> None:
    with open(csv_path, "r", encoding="utf-8") as f:
        cur.copy_expert(f"COPY {table_name} FROM STDIN WITH CSV HEADER NULL ''", f)


def main() -> None:
    data_dir = Path("data")
    conn = get_conn()
    conn.autocommit = False

    try:
        with conn.cursor() as cur:
            # Make script idempotent (safe to re-run)
            cur.execute(
                """
                TRUNCATE TABLE
                    fact_llm_requests,
                    stg_llm_requests,
                    data_quality_log,
                    dim_models,
                    dim_prompts,
                    dim_intents,
                    dim_merchants,
                    dim_date
                RESTART IDENTITY CASCADE;
                """
            )

            # 1. Load Dimension Tables
            for dim_table in ["dim_models", "dim_prompts", "dim_intents", "dim_merchants", "dim_date"]:
                copy_csv(cur, dim_table, data_dir / f"{dim_table}.csv")
                print(f"Loaded {dim_table}")

            # 2. Load Raw Telemetry into Unindexed Staging Table
            copy_csv(cur, "stg_llm_requests", data_dir / "raw_llm_requests.csv")
            cur.execute("SELECT COUNT(*) FROM stg_llm_requests;")
            stg_count = cur.fetchone()[0]
            print(f"Loaded {stg_count:,} raw rows into stg_llm_requests")

            # 3. Run Data Quality Checks and Log to data_quality_log
            cur.execute(
                """
                INSERT INTO data_quality_log (check_name, rows_flagged, severity)
                SELECT 'duplicate_request_id', COUNT(*) - COUNT(DISTINCT request_id), 'WARNING'
                FROM stg_llm_requests;
                """
            )
            cur.execute(
                """
                INSERT INTO data_quality_log (check_name, rows_flagged, severity)
                SELECT 'null_latency_504_timeout', COUNT(*), 'INFO'
                FROM stg_llm_requests
                WHERE status_code = 504 AND latency_ms IS NULL;
                """
            )
            cur.execute(
                """
                INSERT INTO data_quality_log (check_name, rows_flagged, severity)
                SELECT 'unmapped_model_id', COUNT(*), 'ERROR'
                FROM stg_llm_requests s
                LEFT JOIN dim_models m ON s.model_id = m.model_id
                WHERE m.model_id IS NULL;
                """
            )

            # 4. Clean, Deduplicate, Map Orphaned Key, and Load Fact Table
            cur.execute(
                """
                INSERT INTO fact_llm_requests (
                    request_id, session_id, turn_number, date_id, merchant_id,
                    model_id, prompt_id, intent_id, input_tokens, cached_tokens,
                    output_tokens, latency_ms, status_code, escalated_to_human,
                    user_abandoned, compliance_flag, api_cost_usd
                )
                SELECT DISTINCT ON (s.request_id)
                    s.request_id,
                    s.session_id,
                    s.turn_number,
                    s.date_id,
                    s.merchant_id,
                    COALESCE(m.model_id, 'mdl_mid_4o_mini') AS model_id,
                    s.prompt_id,
                    s.intent_id,
                    s.input_tokens,
                    s.cached_tokens,
                    s.output_tokens,
                    s.latency_ms,
                    s.status_code,
                    s.escalated_to_human,
                    s.user_abandoned,
                    s.compliance_flag,
                    s.api_cost_usd
                FROM stg_llm_requests s
                LEFT JOIN dim_models m ON s.model_id = m.model_id
                ORDER BY s.request_id;
                """
            )

            # 5. Verify Final Counts and Audit Log
            cur.execute("SELECT COUNT(*) FROM fact_llm_requests;")
            fact_count = cur.fetchone()[0]
            print(f"\nLoaded {fact_count:,} clean rows into fact_llm_requests (FKs enforced).")

            cur.execute("SELECT log_id, check_name, rows_flagged, severity FROM data_quality_log ORDER BY log_id;")
            print("\n=== data_quality_log ===")
            for row in cur.fetchall():
                print(f"  #{row[0]} | {row[1]:28s} | rows={row[2]:5d} | {row[3]}")

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()