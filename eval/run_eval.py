"""
eval/run_eval.py: Runs baseline.py and brew_buddy.py (cold cache) on eval/questions.txt,
computes token/cost/latency metrics, optionally runs LLM-as-judge, and prints
the Markdown comparison table.
"""

import json
import os
from pathlib import Path
import statistics
import sys
from typing import Dict, List

from dotenv import load_dotenv
from groq import Groq

# Allow importing root modules when executed as `python eval/run_eval.py`
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import baseline  # noqa: E402
import brew_buddy  # noqa: E402
from eval.judge import judge_answer, load_expected_criteria  # noqa: E402

load_dotenv()

# Published Groq API rates (USD per 1M tokens)
MODEL_PRICING_USD_PER_M: Dict[str, Dict[str, float]] = {
    "openai/gpt-oss-120b": {"in": 0.33, "out": 0.71},
    "openai/gpt-oss-20b": {"in": 0.17, "out": 0.36},
    "llama-3.3-70b-versatile": {"in": 0.59, "out": 0.79},
    "llama-3.1-8b-instant": {"in": 0.05, "out": 0.08},
    "deterministic": {"in": 0.0, "out": 0.0},
    "cache": {"in": 0.0, "out": 0.0},
}

USD_TO_INR = float(os.getenv("USD_TO_INR", "86.0"))


def calc_question_cost_inr(model: str, input_tokens: int, output_tokens: int) -> float:
    rates = MODEL_PRICING_USD_PER_M.get(model, MODEL_PRICING_USD_PER_M["openai/gpt-oss-120b"])
    cost_usd = (input_tokens / 1_000_000) * rates["in"] + (output_tokens / 1_000_000) * rates["out"]
    return cost_usd * USD_TO_INR


def summarize(rows: List[dict], default_model: str) -> dict:
    n = len(rows)
    avg_in = sum(r["input_tokens"] for r in rows) / n
    avg_out = sum(r["output_tokens"] for r in rows) / n
    latencies = [r["latency_s"] for r in rows]
    avg_lat = sum(latencies) / n
    median_lat = statistics.median(latencies)
    total_cost_inr = sum(
        calc_question_cost_inr(r.get("model", default_model), r["input_tokens"], r["output_tokens"])
        for r in rows
    )
    cost_per_1k_inr = (total_cost_inr / n) * 1000.0
    good_count = sum(1 for r in rows if r.get("judge_verdict") == "GOOD")
    return {
        "avg_input_tokens": round(avg_in, 1),
        "avg_output_tokens": round(avg_out, 1),
        "est_cost_per_1000_inr": round(cost_per_1k_inr, 2),
        "avg_latency_s": round(avg_lat, 2),
        "median_latency_s": round(median_lat, 2),
        "good_answers": good_count,
        "total": n,
    }


def main() -> None:
    questions = [
        q.strip()
        for q in (ROOT / "eval" / "questions.txt").read_text(encoding="utf-8").splitlines()
        if q.strip()
    ]
    criteria = load_expected_criteria(str(ROOT / "eval" / "expected.md"))
    judge_client = Groq(api_key=os.environ["GROQ_API_KEY"], max_retries=4, timeout=30.0)

    print(f"Running baseline on {len(questions)} questions...")
    base_results = []
    for idx, q in enumerate(questions):
        res = baseline.answer(q)
        res["model"] = os.getenv("GROQ_BIG_MODEL", "openai/gpt-oss-120b")
        verdict = judge_answer(q, criteria[idx], res["answer"], judge_client)
        res["judge_verdict"] = verdict["verdict"]
        res["judge_raw"] = verdict["raw"]
        base_results.append(res)
        print(f"  [Baseline {idx+1:02d}/15] in={res['input_tokens']} out={res['output_tokens']} {res['latency_s']}s -> {verdict['verdict']}")

    (ROOT / "results_baseline.json").write_text(
        json.dumps(base_results, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(f"\nRunning optimized brew_buddy (cold cache) on {len(questions)} questions...")
    opt_results = []
    for idx, q in enumerate(questions):
        res = brew_buddy.answer(q, use_cache=False)
        verdict = judge_answer(q, criteria[idx], res["answer"], judge_client)
        res["judge_verdict"] = verdict["verdict"]
        res["judge_raw"] = verdict["raw"]
        opt_results.append(res)
        print(f"  [Mine     {idx+1:02d}/15] route={res['route']} model={res['model']} in={res['input_tokens']} out={res['output_tokens']} {res['latency_s']}s -> {verdict['verdict']}")

    (ROOT / "results_optimized.json").write_text(
        json.dumps(opt_results, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # Also measure a warm-cache pass for completeness
    warm_cache_latencies = []
    for q in questions:
        brew_buddy.answer(q, use_cache=True)  # populate
    for q in questions:
        r = brew_buddy.answer(q, use_cache=True)
        warm_cache_latencies.append(r["latency_s"])

    base_summary = summarize(base_results, os.getenv("GROQ_BIG_MODEL", "openai/gpt-oss-120b"))
    opt_summary = summarize(opt_results, os.getenv("GROQ_SMALL_MODEL", "openai/gpt-oss-20b"))

    report = {
        "baseline": base_summary,
        "optimized_cold_cache": opt_summary,
        "warm_cache_avg_latency_s": round(sum(warm_cache_latencies) / len(warm_cache_latencies), 5),
        "pricing_usd_per_1m": MODEL_PRICING_USD_PER_M,
        "usd_to_inr": USD_TO_INR,
    }
    (ROOT / "eval" / "eval_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print("\n| Version | Avg input tokens | Avg output tokens | Est. cost per 1,000 questions (₹) | Avg latency (s) | Median latency (s) | Good answers (out of 15) |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    print(
        f"| Baseline | {base_summary['avg_input_tokens']} | {base_summary['avg_output_tokens']} | "
        f"₹{base_summary['est_cost_per_1000_inr']} | {base_summary['avg_latency_s']} | {base_summary['median_latency_s']} | {base_summary['good_answers']}/15 |"
    )
    print(
        f"| Mine (cold cache) | {opt_summary['avg_input_tokens']} | {opt_summary['avg_output_tokens']} | "
        f"₹{opt_summary['est_cost_per_1000_inr']} | {opt_summary['avg_latency_s']} | {opt_summary['median_latency_s']} | {opt_summary['good_answers']}/15 |"
    )


if __name__ == "__main__":
    main()
