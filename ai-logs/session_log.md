# AI Session Log — Daily Brew Assignment (Part B + Part C)

---

## 1. Initial Build (Part B + Part C + Tests)
- **Scope:** Set up project guidelines (`AGENTS.md`), **Part B** (Brew Buddy optimization with Groq), and **Part C** ("Where is my order?" internal support tool with SQLite + FastAPI).
- **AI Actions:**
  - Created `AGENTS.md`, `.env.example`, `.gitignore`, `requirements.txt`.
  - Built 20 flat KB entries (`kb/kb-001.md`–`kb/kb-020.md`).
  - Wired `baseline.py` to Groq and built `brew_buddy.py` with deterministic order-status bypass, BM25 + Hinglish synonym retrieval (`top_k=3`), `20B`/`120B` model routing, and normalized response caching.
  - Created 15-question eval set (`eval/questions.txt`, `eval/expected.md`) and benchmark/judge scripts (`eval/run_eval.py`, `eval/judge.py`).
  - Created Part C dataset generator (`support_tool/seed_data.py` -> 1,000 orders, 80 tickets), SQLite backend (`support_tool/db.py`), and FastAPI web UI (`support_tool/app.py`, `support_tool/static/index.html`).
  - Wrote pytest suite (`tests/test_brew_buddy.py`, `tests/test_support_tool.py`) and caught import-time default `db_path` binding in `db.py` (`9 passed`).

---

## 2. Live Groq Setup & Initial Benchmark
- **Prompt:** Run Part B evaluation using the configured Groq API key.
- **AI Actions:**
  - Moved `GROQ_API_KEY` from `.env.example` into `.env` (gitignored) and restored `.env.example` placeholder.
  - Discovered `llama-3.3-70b-versatile` was not enabled on the Groq account; switched to `openai/gpt-oss-120b` (big) and `openai/gpt-oss-20b` (small).
  - Added `reasoning_effort="low"` in `brew_buddy.py` after observing high hidden reasoning-token overhead, and added `max_retries=4` for transient SSL timeouts.
  - Ran `eval/run_eval.py` and iteratively refined `COMPACT_SYSTEM_PROMPT` when Q2, Q4, and Q13 initially dropped KB details.

---

## 3. Running Part C & Code Walkthrough
- **Prompt:** Start Part C UI and explain the project architecture.
- **AI Actions:**
  - Started `uvicorn support_tool.app:app --host 127.0.0.1 --port 8000` (verified `200 OK` on `/`, `/api/stats`, `/api/tickets`).
  - Documented file-by-file responsibilities and design choices.

---

## 4. External Review Fixes & Verification
- **Prompt:** Fix 7 issues found in external review (Unicode cache key, SQLite `UPPER()` scan, sample customer contamination, Dubai bonus wording, prompt/judge strictness, median latency, hand-scoring).
- **AI Actions:**
  1. **Unicode cache key (`brew_buddy.py`):** Replaced ASCII-only regex with `unicodedata` (`L*`, `M*`, `N*`) and guarded empty keys; added `test_unicode_cache_keys_and_empty_guard`.
  2. **SQLite index usage (`support_tool/db.py`):** Removed `UPPER()` from SQL `WHERE`, uppercased in Python, verified `MULTI-INDEX OR` `SEARCH ... USING INDEX` with `EXPLAIN QUERY PLAN`, and timed a temporary 100,000-row DB (`0.905–1.009 ms` median).
  3. **Sample customer isolation (`support_tool/seed_data.py`):** Excluded the 3 seed phone numbers from generated orders and reseeded CSVs + `support.db`, restoring `T502` (`returned/RTO`) suggested reply while keeping delayed (`84`) and multi-ticket (`7`) flags active.
  4. **Dubai section (`README.md`):** Reworded as a proposed design (not implemented).
  5. **Strict judge (`eval/judge.py`) & median latency (`eval/run_eval.py`):** Updated `JUDGE_SYSTEM` and added `median_latency_s`.

---

## 5. Hinglish Script & Retrieval Follow-Up + Final Hand-Scored Results
- **Prompt:** Fix Devanagari replies on Latin-letter Hinglish queries, test 3 unseen Hinglish/delivery questions, re-run `pytest -v` and `eval/run_eval.py`, then update `README.md` and `AI_NOTES.md` with hand-scored results (`14/15` each on facts).
- **AI Actions:**
  - Added `detect_script_instruction()` in `brew_buddy.py` (tested via `test_detect_script_instruction`) and expanded `HINGLISH_SYNONYMS` (`stir`, `dissolve`) after testing 3 unseen questions (`"instant coffee kaise banate hain?"`, `"cold brew fridge me kitne din tak fresh rehta hai?"`, `"If I order today, how many days for delivery to Mumbai?"`).
  - Verified `pytest -v`: **11 passed**.
  - Re-ran `python eval/run_eval.py`:
    - Baseline: `1218.5` avg in, `174.2` avg out, `₹45.22`/1k, avg `2.36s`, median `0.82s`, hand-scored `14/15` (failed Q13).
    - Mine (cold cache): `367.6` avg in, `66.1` avg out, `₹9.85`/1k, avg `2.62s` (skewed by `32.96s` Q01 retry spike), median `0.50s`, hand-scored `14/15` (failed Q13; Q7/Q8 replied in English rather than Hinglish).
  - Updated `README.md` and `AI_NOTES.md` with final verified metrics and remaining limitations.
