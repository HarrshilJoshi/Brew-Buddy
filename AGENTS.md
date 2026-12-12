# AGENTS.md — Project Guide for AI Coding Assistants

## Overview
This repository contains the Daily Brew take-home assignment:
1. **Part B (`baseline.py`, `brew_buddy.py`, `kb/`, `eval/`)**: Optimizing the "Brew Buddy" AI customer assistant for lower token cost and latency without sacrificing answer quality, measured on a 15-question eval set.
2. **Part C (`support_tool/`)**: An internal "Where is my order?" support tool backed by SQLite, seeded from `orders.csv` (~1,000 rows) and `tickets.csv`, with a FastAPI web UI.

## Repository Structure
- `kb/` — Flat directory of Daily Brew knowledge-base entries (`kb-001.md` to `kb-020.md`). Do not create subdirectories inside `kb/` because `baseline.py` uses `glob.glob("kb/*")`.
- `baseline.py` — Starter naive implementation (sends full KB to the big model on every call). Keep intact and functional for fair A/B comparison.
- `brew_buddy.py` — Optimized Brew Buddy pipeline (deterministic order-status bypass, BM25 + Hinglish-aware retrieval, model routing, response caching).
- `config/markets.json` — Multi-country configuration example (India / UAE-Dubai bonus).
- `eval/` — `questions.txt` (15 test prompts), `expected.md` (expected criteria), `run_eval.py` (benchmark runner), `judge.py` (LLM-as-judge scorer).
- `support_tool/` — `seed_data.py`, `db.py`, `app.py`, `static/index.html`, `orders.csv`, `tickets.csv`.
- `tests/` — Pytest unit and integration tests for retrieval, routing, caching, SQLite search, flags, and suggested replies.

## How to Run
- Install dependencies: `pip install -r requirements.txt`
- Set `GROQ_API_KEY` in `.env` (copy `.env.example` to `.env`).
- Run Part B evaluation: `python eval/run_eval.py`
- Run Part C support tool: `uvicorn support_tool.app:app --reload --port 8000`
- Run tests: `pytest -v`

## Conventions & Constraints ("What NOT to do")
1. **Never commit secrets or `.env` files.** Keep API keys strictly in `.env` and read via `python-dotenv` / `os.environ`.
2. **Do not modify the core baseline prompt/behavior in `baseline.py`** except plugging in `call_llm` with Groq so baseline vs. optimized comparisons remain honest.
3. **Never give medical advice** in Brew Buddy deterministic rules, prompts, or support reply templates—always direct pregnancy, heart condition, or medication questions to a doctor.
4. **Keep `kb/` entries concise and factual.** Each file must have `id`, `topic`, and `text` fields matching the starter format.
5. **Report honest measurements only.** Cold-cache benchmark numbers must be measured from real runs without cache pre-warming.
6. **Verify with tests before concluding.** Run `pytest -v` after edits to retrieval, routing, or SQLite queries.
