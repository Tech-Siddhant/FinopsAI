import json
import os
import time
from pathlib import Path

import numpy as np
import pandas as pd
from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

load_dotenv()

MODEL_CANDIDATES = ["gemini-3.5-flash", "gemini-3.8-flash"]
SYSTEM_PROMPT = (
    "You are a B2B FinTech merchant support copilot. "
    "Answer concisely, accurately, and follow compliance rules."
)

PROMPTS_BY_INTENT = {
    "Account_FAQ": [
        "How do I reset my merchant dashboard 2FA device?",
        "What is the standard payout settlement schedule for INR bank accounts?",
        "Where can I add a secondary finance team member with read-only access?",
        "How do I update our registered business support email address?",
        "Why is the Export CSV button greyed out on my Settlements tab?",
        "Can I download a monthly statement of all settled batches?",
        "How do I switch my dashboard notification preferences to Slack?",
        "What is the minimum payout threshold for domestic transfers?",
        "How do I rotate my dashboard login password?",
        "Where do I find my Merchant ID for support tickets?",
    ],
    "API_Integration": [
        'Our webhook endpoint keeps returning HTTP 401 on `payment.captured`. Payload: {"event":"payment.captured","id":"evt_9921","amount":45000,"currency":"INR"}. How do I verify the X-Signature HMAC header in Python?',
        'Getting `ERR_INVALID_IDEMPOTENCY_KEY` when retrying POST `/v1/payouts` after a 504 timeout: {"account":"acc_772","amount":12000,"key":"req_01"}. What format is required?',
        'Node.js SDK v3.4 throws `TimeoutError: connect ETIMEDOUT 104.18.22.11:443` during bulk refund batches of 200 items. Should we reduce batch size or increase timeout?',
        'Webhook retries stopped after 6 attempts with `502 Bad Gateway` from our Nginx reverse proxy. Can we replay missed events from the last 12 hours via API?',
        'In sandbox mode, `POST /v1/orders` returns `400 Bad Request: amount must be integer in minor units` when passing `199.50`. Confirm expected format for INR and USD.',
        'Our Go service sees duplicate `settlement.processed` webhooks within 200ms. How should we deduplicate using `event_id` safely?',
        'Getting `429 Too Many Requests` on `GET /v1/transactions` during nightly reconciliation. What is the exact rate limit and recommended pagination cursor?',
        'Python `requests.post` fails SSL verification on webhook test endpoint with `CERTIFICATE_VERIFY_FAILED`. What TLS version is required?',
        'Refund API returned `status: pending` for 48 hours on card `visa_4242`: {"refund_id":"rfnd_8831","reason":"duplicate"}. Which webhook event confirms completion?',
        'How do I pass custom metadata fields in `POST /v1/payment_links` without exceeding the 15-key limit?',
    ],
    "Billing_Invoice": [
        "Why was our Starter plan charged $29 plus an extra $6.40 usage fee this month?",
        "Where can I download our GST tax invoice for November with our GSTIN included?",
        "If we upgrade from Starter ($29/mo) to Growth ($149/mo) mid-cycle, how is proration calculated?",
        "Our corporate card expired and the invoice shows Past Due. How do I retry payment?",
        "Do annual Growth plans receive a discount compared to monthly billing?",
        "Why does our invoice list two separate line items for platform fee and international FX?",
        "How do I update the billing address and tax ID on future monthly invoices?",
        "Can we split platform billing across two different entity accounts?",
        "What happens to API access if a monthly subscription invoice fails twice?",
        "Can I get an itemized breakdown of dispute fees vs subscription fees for Q3?",
    ],
    "KYC_Verification": [
        "Our merchant KYC was rejected with reason `PAN_NAME_MISMATCH`. What exact documents are required to resubmit?",
        "How long does Beneficial Ownership (UBO) verification take for a private limited company?",
        "Payouts are currently on hold pending bank account penny-drop verification. What triggers a retry?",
        "Can we accept live domestic payments while international KYC review is still pending?",
        "Our business changed from sole proprietorship to LLP. Do we need full re-KYC?",
        "Uploaded Certificate of Incorporation was flagged as blurry. What resolution and file format do you accept?",
        "Why did our monthly GMV limit get capped at $10,000 during Tier-1 KYC?",
        "A director's address proof is older than 90 days. Which alternative documents meet RBI/compliance rules?",
        "Can an authorized signatory complete video KYC on behalf of the primary director?",
        "How do we appeal an automated AML watchlist false positive on our company name?",
    ],
    "Dispute_Chargeback": [
        "We received a Visa reason code 10.4 (Other Fraud - Card Absent) chargeback for $840. What evidence is mandatory to contest it?",
        "What is the exact deadline in days to submit representment evidence for a Mastercard 4837 dispute?",
        "A customer opened a bank dispute even though we already issued a full refund yesterday. How do we prevent double debit?",
        "Our chargeback ratio hit 0.95% this month. At what threshold does card network monitoring kick in?",
        "Can we auto-accept disputes under $15 via API to save the $15 dispute fee?",
        "Customer claims `Product Not Received` on a digital SaaS license. What proof of delivery wins representment?",
        "Why was the disputed amount plus a $20 fee debited immediately before we submitted evidence?",
        "How do we handle a friendly fraud chargeback when 3DS2 authentication succeeded?",
        "What happens if we miss the 7-day evidence upload window on an Amex inquiry?",
        "Are retrieval requests counted toward our monthly merchant chargeback ratio?",
    ],
}


def call_with_keys_and_models(clients: list[tuple[str, genai.Client]], prompt: str):
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        max_output_tokens=400,
        temperature=0.2,
        thinking_config=types.ThinkingConfig(thinking_budget=0),
    )
    for key_label, client in clients:
        for model_id in MODEL_CANDIDATES:
            for attempt in range(1, 3):
                try:
                    start = time.perf_counter()
                    response = client.models.generate_content(
                        model=model_id,
                        contents=prompt,
                        config=config,
                    )
                    latency_ms = round((time.perf_counter() - start) * 1000, 2)
                    return response, latency_ms, f"{key_label}/{model_id}"
                except errors.APIError as exc:
                    msg = str(exc)
                    if exc.code == 404 or (exc.code == 429 and "PerDay" in msg):
                        print(f"  [{key_label}/{model_id}] Quota/unavailable ({exc.code}). Switching...")
                        break
                    if exc.code in (429, 503) and attempt < 2:
                        print(f"  [{key_label}/{model_id} {exc.code}] Waiting 15s...")
                        time.sleep(15)
                    elif exc.code in (429, 503):
                        print(f"  [{key_label}/{model_id} {exc.code}] Moving to next model/key...")
                        break
                    else:
                        raise
    raise RuntimeError("All key/model combinations hit daily limits.")


def main() -> None:
    keys = [
        ("key2", os.getenv("GEMINI_API_KEY_2")),
        ("key1", os.getenv("GEMINI_API_KEY")),
    ]
    clients = [(label, genai.Client(api_key=k)) for label, k in keys if k]
    if not clients:
        raise RuntimeError("No GEMINI_API_KEY_2 or GEMINI_API_KEY found in .env")

    raw_path = Path("data/micro_benchmark_raw.csv")
    raw_path.parent.mkdir(exist_ok=True)
    records = pd.read_csv(raw_path).to_dict("records") if raw_path.exists() else []

    all_items = [
        (intent, prompt)
        for intent, prompts in PROMPTS_BY_INTENT.items()
        for prompt in prompts
    ]
    total = len(all_items)
    print(f"Starting from {len(records)}/{total} using {len(clients)} API key(s)...")

    for idx in range(len(records), total):
        intent, prompt = all_items[idx]
        response, latency_ms, source = call_with_keys_and_models(clients, prompt)
        usage = response.usage_metadata

        row = {
            "intent_name": intent,
            "input_tokens": usage.prompt_token_count,
            "output_tokens": usage.candidates_token_count,
            "latency_ms": latency_ms,
        }
        records.append(row)
        pd.DataFrame(records).to_csv(raw_path, index=False)

        print(
            f"[{idx + 1}/{total}] {intent:18s} ({source}) | "
            f"in={row['input_tokens']:3d} | out={row['output_tokens']:3d} | {latency_ms:7.1f} ms"
        )
        time.sleep(12.5)  # Respect 5 RPM free-tier limit

    df = pd.DataFrame(records)
    summary = {}
    for intent, grp in df.groupby("intent_name"):
        summary[intent] = {
            "n": int(len(grp)),
            "input_tokens_mean": round(float(grp["input_tokens"].mean()), 2),
            "input_tokens_std": round(float(grp["input_tokens"].std(ddof=1)), 2),
            "output_tokens_mean": round(float(grp["output_tokens"].mean()), 2),
            "output_tokens_std": round(float(grp["output_tokens"].std(ddof=1)), 2),
            "latency_ms_mean": round(float(grp["latency_ms"].mean()), 2),
            "latency_ms_std": round(float(grp["latency_ms"].std(ddof=1)), 2),
            "latency_ms_p95": round(float(np.percentile(grp["latency_ms"], 95)), 2),
        }

    with open("data/calibration_params.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print("\n=== Calibration Summary ===")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()