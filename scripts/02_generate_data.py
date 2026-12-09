import json
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 42
TARGET_CLEAN_ROWS = 300_000
START_DATE = "2026-06-01"
END_DATE = "2026-11-30"
AB_TEST_START = "2026-09-01"


def build_dim_models() -> pd.DataFrame:
    return pd.DataFrame(
        [
            ("mdl_frontier_gpt4o", "OpenAI", "gpt-4o", "Frontier", 2.50, 1.25, 10.00),
            ("mdl_frontier_claude", "Anthropic", "claude-sonnet-4.6", "Frontier", 3.00, 0.30, 15.00),
            ("mdl_mid_gemini_pro", "Google", "gemini-2.5-pro", "Mid", 1.25, 0.125, 10.00),
            ("mdl_mid_4o_mini", "OpenAI", "gpt-4o-mini", "Mid", 0.15, 0.075, 0.60),
            ("mdl_small_flash", "Google", "gemini-3.6-flash", "Small", 0.75, 0.075, 3.75),
            ("mdl_small_haiku", "Anthropic", "claude-haiku-5.5", "Small", 0.10, 0.01, 0.50),
        ],
        columns=[
            "model_id",
            "provider",
            "model_name",
            "tier",
            "input_cost_per_1m",
            "cached_input_cost_per_1m",
            "output_cost_per_1m",
        ],
    )

def build_dim_prompts() -> pd.DataFrame:
    return pd.DataFrame(
        [
            ("prm_v2_2", "Prompt_v2.2", "2026-06-01", "Control", 420),
            ("prm_v2_3", "Prompt_v2.3", "2026-09-01", "Treatment", 320),
        ],
        columns=[
            "prompt_id",
            "prompt_version",
            "release_date",
            "experiment_group",
            "system_prompt_tokens",
        ],
    )


def build_dim_intents() -> pd.DataFrame:
    return pd.DataFrame(
        [
            ("int_faq", "Account_FAQ", "Low", True, 4.50),
            ("int_api", "API_Integration", "Medium", True, 12.00),
            ("int_bill", "Billing_Invoice", "Medium", True, 6.50),
            ("int_kyc", "KYC_Verification", "High", False, 15.00),
            ("int_disp", "Dispute_Chargeback", "High", False, 22.00),
        ],
        columns=[
            "intent_id",
            "intent_name",
            "risk_level",
            "routing_eligible",
            "human_ticket_cost_usd",
        ],
    )


def build_dim_merchants(rng: np.random.Generator, n_merchants: int = 500) -> pd.DataFrame:
    tiers = rng.choice(["Starter", "Growth", "Enterprise"], size=n_merchants, p=[0.60, 0.30, 0.10])
    sub_map = {"Starter": 29.00, "Growth": 149.00, "Enterprise": 499.00}
    regions = rng.choice(["India", "US", "EU", "UK", "SEA"], size=n_merchants, p=[0.35, 0.30, 0.15, 0.10, 0.10])
    signup_offsets = rng.integers(30, 540, size=n_merchants)
    signups = pd.to_datetime(START_DATE) - pd.to_timedelta(signup_offsets, unit="D")

    return pd.DataFrame(
        {
            "merchant_id": [f"mrc_{i:04d}" for i in range(1, n_merchants + 1)],
            "plan_tier": tiers,
            "monthly_subscription_usd": [sub_map[t] for t in tiers],
            "signup_date": signups.strftime("%Y-%m-%d"),
            "region": regions,
        }
    )


def build_dim_date() -> pd.DataFrame:
    dates = pd.date_range(START_DATE, END_DATE, freq="D")
    return pd.DataFrame(
        {
            "date_id": dates.strftime("%Y%m%d").astype(int),
            "full_date": dates.strftime("%Y-%m-%d"),
            "week_start": (dates - pd.to_timedelta(dates.dayofweek, unit="D")).strftime("%Y-%m-%d"),
            "month": dates.strftime("%Y-%m"),
            "is_weekend": dates.dayofweek >= 5,
            "is_peak_billing_day": dates.day <= 3,
        }
    )


def lognormal_samples(rng: np.random.Generator, mean: float, std: float, size: int) -> np.ndarray:
    variance = std ** 2
    sigma2 = np.log(1.0 + variance / (mean ** 2))
    mu = np.log(mean) - 0.5 * sigma2
    return np.maximum(10, np.round(rng.lognormal(mu, np.sqrt(sigma2), size=size))).astype(int)


def main() -> None:
    rng = np.random.default_rng(SEED)
    out_dir = Path("data")
    out_dir.mkdir(exist_ok=True)

    with open(out_dir / "calibration_params.json", "r", encoding="utf-8") as f:
        calib = json.load(f)

    dim_models = build_dim_models()
    dim_prompts = build_dim_prompts()
    dim_intents = build_dim_intents()
    dim_merchants = build_dim_merchants(rng)
    dim_date = build_dim_date()

    dim_models.to_csv(out_dir / "dim_models.csv", index=False)
    dim_prompts.to_csv(out_dir / "dim_prompts.csv", index=False)
    dim_intents.to_csv(out_dir / "dim_intents.csv", index=False)
    dim_merchants.to_csv(out_dir / "dim_merchants.csv", index=False)
    dim_date.to_csv(out_dir / "dim_date.csv", index=False)

    # Identify ~4% of Starter merchants as automated retry-loop power users (Scenario 3)
    starter_ids = dim_merchants.loc[dim_merchants["plan_tier"] == "Starter", "merchant_id"].to_numpy()
    n_bleed = max(1, int(round(len(starter_ids) * 0.04)))
    bleed_merchants = set(rng.choice(starter_ids, size=n_bleed, replace=False))

    # Build multi-turn sessions totaling exactly TARGET_CLEAN_ROWS requests
    session_turns = []
    session_merchants = []
    session_intents = []
    session_dates = []

    merchant_ids = dim_merchants["merchant_id"].to_numpy()
    merchant_weights = np.where(
        dim_merchants["plan_tier"] == "Enterprise", 3.5,
        np.where(dim_merchants["plan_tier"] == "Growth", 1.8, 0.8),
    )
    # Give bleed merchants heavy automated session volume
    for i, mid in enumerate(merchant_ids):
        if mid in bleed_merchants:
            merchant_weights[i] = 18.0
    merchant_probs = merchant_weights / merchant_weights.sum()

    intent_ids = ["int_faq", "int_api", "int_bill", "int_kyc", "int_disp"]
    intent_probs = [0.38, 0.24, 0.16, 0.12, 0.10]

    date_ids = dim_date["date_id"].to_numpy()
    date_weights = np.where(dim_date["is_peak_billing_day"], 1.35, np.where(dim_date["is_weekend"], 0.70, 1.0))
    date_probs = date_weights / date_weights.sum()

    total_rows = 0
    while total_rows < TARGET_CLEAN_ROWS:
        batch_n = 20_000
        m_batch = rng.choice(merchant_ids, size=batch_n, p=merchant_probs)
        i_batch = rng.choice(intent_ids, size=batch_n, p=intent_probs)
        d_batch = rng.choice(date_ids, size=batch_n, p=date_probs)

        # Bleed merchants trigger 4-7 turn retry loops on API_Integration
        is_bleed_api = np.array([(m in bleed_merchants) and (it == "int_api") for m, it in zip(m_batch, i_batch)])
        t_batch = np.where(
            is_bleed_api,
            rng.integers(4, 8, size=batch_n),
            rng.choice([1, 2, 3, 4], size=batch_n, p=[0.55, 0.27, 0.12, 0.06]),
        )

        for m, it, d, t in zip(m_batch, i_batch, d_batch, t_batch):
            if total_rows + t > TARGET_CLEAN_ROWS:
                t = TARGET_CLEAN_ROWS - total_rows
            session_merchants.append(m)
            session_intents.append(it)
            session_dates.append(d)
            session_turns.append(int(t))
            total_rows += int(t)
            if total_rows >= TARGET_CLEAN_ROWS:
                break

    # Expand sessions into request-level arrays
    n_sessions = len(session_turns)
    session_id_arr = np.repeat([f"sess_{i:06d}" for i in range(1, n_sessions + 1)], session_turns)
    turn_number_arr = np.concatenate([np.arange(1, t + 1) for t in session_turns])
    merchant_arr = np.repeat(session_merchants, session_turns)
    intent_arr = np.repeat(session_intents, session_turns)
    date_arr = np.repeat(session_dates, session_turns)
    request_id_arr = np.array([f"req_{i:07d}" for i in range(1, TARGET_CLEAN_ROWS + 1)])

    # Prompt A/B split starting 2026-09-01
    ab_cutoff = int(AB_TEST_START.replace("-", ""))
    is_post_ab = date_arr >= ab_cutoff
    prompt_arr = np.where(
        is_post_ab & (rng.random(TARGET_CLEAN_ROWS) < 0.50),
        "prm_v2_3",
        "prm_v2_2",
    )

    # Model routing (Scenario 1: 65% of low-risk Account_FAQ still hit Frontier)
    model_arr = np.empty(TARGET_CLEAN_ROWS, dtype=object)
    faq_mask = intent_arr == "int_faq"
    api_mask = intent_arr == "int_api"
    bill_mask = intent_arr == "int_bill"
    high_mask = (intent_arr == "int_kyc") | (intent_arr == "int_disp")

    model_arr[faq_mask] = rng.choice(
        ["mdl_frontier_gpt4o", "mdl_frontier_claude", "mdl_small_flash", "mdl_small_haiku"],
        size=faq_mask.sum(),
        p=[0.40, 0.25, 0.25, 0.10],
    )
    model_arr[api_mask] = rng.choice(
        ["mdl_mid_gemini_pro", "mdl_mid_4o_mini", "mdl_frontier_gpt4o"],
        size=api_mask.sum(),
        p=[0.45, 0.30, 0.25],
    )
    model_arr[bill_mask] = rng.choice(
        ["mdl_mid_4o_mini", "mdl_mid_gemini_pro", "mdl_small_flash"],
        size=bill_mask.sum(),
        p=[0.55, 0.30, 0.15],
    )
    model_arr[high_mask] = rng.choice(
        ["mdl_frontier_gpt4o", "mdl_frontier_claude"],
        size=high_mask.sum(),
        p=[0.55, 0.45],
    )

    # Calibrated tokens from micro_benchmark + multi-turn context growth
    intent_to_name = dict(zip(dim_intents["intent_id"], dim_intents["intent_name"]))
    input_tokens = np.zeros(TARGET_CLEAN_ROWS, dtype=int)
    output_tokens = np.zeros(TARGET_CLEAN_ROWS, dtype=int)

    for iid, iname in intent_to_name.items():
        mask = intent_arr == iid
        cnt = mask.sum()
        in_mean = calib[iname]["input_tokens_mean"]
        in_std = max(calib[iname]["input_tokens_std"], 5.0)
        out_mean = calib[iname]["output_tokens_mean"]
        out_std = max(calib[iname]["output_tokens_std"], 20.0)

        # Add system prompt + conversation history for multi-turn realism
        base_in = lognormal_samples(rng, in_mean + 400, in_std * 4, cnt)
        if iid == "int_api":
            # Heavy tail for pasted stack traces/JSON
            base_in += lognormal_samples(rng, 450, 500, cnt)

        input_tokens[mask] = base_in + (turn_number_arr[mask] - 1) * 240
        output_tokens[mask] = lognormal_samples(rng, out_mean, out_std, cnt)

    # Scenario 2: Prompt_v2.3 cuts tokens by ~18%
    v23_mask = prompt_arr == "prm_v2_3"
    input_tokens[v23_mask] = np.maximum(50, np.round(input_tokens[v23_mask] * 0.82)).astype(int)
    output_tokens[v23_mask] = np.maximum(20, np.round(output_tokens[v23_mask] * 0.82)).astype(int)

    # Cached tokens (higher on repeat turns and Account_FAQ)
    cache_rate = np.where(turn_number_arr > 1, 0.45, np.where(faq_mask, 0.30, 0.10))
    cached_tokens = np.round(input_tokens * cache_rate * rng.uniform(0.7, 1.0, size=TARGET_CLEAN_ROWS)).astype(int)
    cached_tokens = np.minimum(cached_tokens, input_tokens)

    # Heavy-tailed Gamma latency scaling with output_tokens & model tier
    tier_map = dict(zip(dim_models["model_id"], dim_models["tier"]))
    tier_arr = np.array([tier_map[m] for m in model_arr])
    tier_base_ms = np.where(tier_arr == "Small", 550.0, np.where(tier_arr == "Mid", 1050.0, 1650.0))

    raw_latency = tier_base_ms + output_tokens * 5.2 + rng.gamma(shape=2.2, scale=420.0, size=TARGET_CLEAN_ROWS)
    raw_latency[v23_mask] *= 0.85  # Prompt_v2.3 speed improvement

    # Occasional HTTP 429 rate-limit spikes
    status_code = np.where(rng.random(TARGET_CLEAN_ROWS) < 0.012, 429, 200)
    raw_latency[status_code == 429] += rng.uniform(1800, 3800, size=(status_code == 429).sum())
    latency_ms = np.round(raw_latency, 2)

    # Scenario 4: Latency Cliff (flat ~6% <= 3500ms, ~10% 3500-4500ms, non-linear spike > 4500ms)
    abandon_prob = np.where(
        latency_ms <= 3500, 0.06,
        np.where(latency_ms <= 4500, 0.10, np.minimum(0.65, 0.14 + ((latency_ms - 4500) / 2500.0) ** 1.4 * 0.22)),
    )
    user_abandoned = rng.random(TARGET_CLEAN_ROWS) < abandon_prob

    # Escalation to human
    esc_prob = np.where(high_mask, 0.18, np.where(api_mask, 0.12, 0.05))
    escalated_to_human = (~user_abandoned) & (rng.random(TARGET_CLEAN_ROWS) < esc_prob)

    # Scenario 2: Compliance flag elevation on Dispute_Chargeback for Prompt_v2.3
    disp_mask = intent_arr == "int_disp"
    kyc_mask = intent_arr == "int_kyc"
    comp_prob = np.full(TARGET_CLEAN_ROWS, 0.002)
    comp_prob[kyc_mask] = 0.020
    comp_prob[disp_mask & (~v23_mask)] = 0.022
    comp_prob[disp_mask & v23_mask] = 0.035  # Statistically detectable regression
    compliance_flag = rng.random(TARGET_CLEAN_ROWS) < comp_prob

    # KPI 1: Exact API Cost USD
    p_in_map = dict(zip(dim_models["model_id"], dim_models["input_cost_per_1m"]))
    p_cache_map = dict(zip(dim_models["model_id"], dim_models["cached_input_cost_per_1m"]))
    p_out_map = dict(zip(dim_models["model_id"], dim_models["output_cost_per_1m"]))

    p_in = np.array([p_in_map[m] for m in model_arr])
    p_cache = np.array([p_cache_map[m] for m in model_arr])
    p_out = np.array([p_out_map[m] for m in model_arr])

    api_cost_usd = np.round(
        ((input_tokens - cached_tokens) * p_in + cached_tokens * p_cache + output_tokens * p_out) / 1_000_000.0,
        6,
    )

    df = pd.DataFrame(
        {
            "request_id": request_id_arr,
            "session_id": session_id_arr,
            "turn_number": turn_number_arr,
            "date_id": date_arr,
            "merchant_id": merchant_arr,
            "model_id": model_arr,
            "prompt_id": prompt_arr,
            "intent_id": intent_arr,
            "input_tokens": input_tokens,
            "cached_tokens": cached_tokens,
            "output_tokens": output_tokens,
            "latency_ms": latency_ms,
            "status_code": status_code,
            "escalated_to_human": escalated_to_human,
            "user_abandoned": user_abandoned,
            "compliance_flag": compliance_flag,
            "api_cost_usd": api_cost_usd,
        }
    )

    # Inject ~1.5% deliberate data dirt (~4,500 rows)
    # 1) ~0.5% (1,500 rows): HTTP 504 timeouts with NULL latency_ms
    idx_504 = rng.choice(TARGET_CLEAN_ROWS, size=1500, replace=False)
    df.loc[idx_504, "status_code"] = 504
    df.loc[idx_504, "latency_ms"] = np.nan
    df.loc[idx_504, "output_tokens"] = 0

    # 2) ~0.2% (600 rows): 1 unmapped model_id ('mdl_deprecated_v1')
    remaining_idx = np.setdiff1d(np.arange(TARGET_CLEAN_ROWS), idx_504)
    idx_unmapped = rng.choice(remaining_idx, size=600, replace=False)
    df.loc[idx_unmapped, "model_id"] = "mdl_deprecated_v1"

    # 3) ~0.8% (2,400 rows): Duplicate request_id rows appended
    idx_dups = rng.choice(TARGET_CLEAN_ROWS, size=2400, replace=False)
    df_dirty = pd.concat([df, df.iloc[idx_dups]], ignore_index=True)

    # Shuffle raw telemetry so duplicates and errors are spread realistically
    df_dirty = df_dirty.sample(frac=1.0, random_state=SEED).reset_index(drop=True)
    df_dirty.to_csv(out_dir / "raw_llm_requests.csv", index=False)

    print(f"Generated {len(df_dirty):,} raw rows ({len(df_dirty) - TARGET_CLEAN_ROWS:,} duplicate rows, 1,500 504-NULLs, 600 unmapped model_ids).")
    print("Saved all 5 dimension CSVs and data/raw_llm_requests.csv.")


if __name__ == "__main__":
    main()