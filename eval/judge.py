"""
eval/judge.py: Optional LLM-as-judge helper (bonus) to score Brew Buddy answers
against eval/expected.md criteria.
"""

import os
import re
from typing import Dict, List

from dotenv import load_dotenv
from groq import Groq

load_dotenv()

JUDGE_SYSTEM = """You are a strict QA evaluator for Daily Brew's customer assistant.
Given a customer question, the expected answer criteria, and the assistant's actual answer:
1. Check EVERY specific fact, number, temperature, timeline, disclaimer, and handoff in the expected criteria (unless explicitly marked optional).
2. If ANY required fact is missing, inaccurate, cut off mid-sentence, hallucinates outside the KB, gives medical advice, or replies in the wrong script/language, return BAD.
3. Return GOOD only if all non-optional criteria are clearly satisfied.

Reply ONLY with JSON in this exact format:
{"verdict": "GOOD" or "BAD", "reason": "short one-sentence explanation"}"""


def load_expected_criteria(path: str = "eval/expected.md") -> List[str]:
    criteria: List[str] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if re.match(r"^\d+\.\s+", line):
                criteria.append(re.sub(r"^\d+\.\s+", "", line))
    return criteria


def judge_answer(question: str, expected: str, actual: str, client: Groq) -> Dict[str, str]:
    model = os.getenv("GROQ_BIG_MODEL", "openai/gpt-oss-120b")
    prompt = (
        f"Question: {question}\n"
        f"Expected criteria: {expected}\n"
        f"Actual answer: {actual}\n"
    )
    kwargs = {
        "model": model,
        "messages": [
            {"role": "system", "content": JUDGE_SYSTEM},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.0,
        "max_tokens": 200,
    }
    if "gpt-oss" in model:
        kwargs["reasoning_effort"] = "low"
    resp = client.chat.completions.create(**kwargs)
    raw = (resp.choices[0].message.content or "").strip()
    verdict = "GOOD" if '"GOOD"' in raw.upper() or "'GOOD'" in raw.upper() else "BAD"
    return {"verdict": verdict, "raw": raw}
