# Daily Brew — Take-Home Assignment (Part B + Part C)

Built for the Daily Brew D2C Coffee assignment:
- **Part B (Mandatory):** Cost- and latency-optimized **Brew Buddy** AI customer assistant (`baseline.py` vs. `brew_buddy.py`) evaluated on 15 realistic & adversarial queries.
- **Part C (Chosen Optional Part):** **"Where is my order?"** internal support dashboard (`support_tool/`) backed by **SQLite** with 1,000 orders, 80 tickets, editable status-based suggested replies, and automated SLA/multi-ticket flags.

---

## Run in Under 5 Minutes

### 1. Install dependencies & configure API key
```bash
pip install -r requirements.txt
cp .env.example .env   # On Windows PowerShell: Copy-Item .env.example .env
```
Add your `GROQ_API_KEY` to `.env` (free-tier Groq keys work out of the box).

### 2. Run Unit Tests (No API Key Needed)
```bash
pytest -v
```

### 3. Run Part B Evaluation (`baseline.py` vs. `brew_buddy.py`)
```bash
python eval/run_eval.py
```
This runs all 15 questions from `eval/questions.txt` through both `baseline.py` (full 20-entry KB + `openai/gpt-oss-120b`) and `brew_buddy.py` (cold cache), scores answers with `eval/judge.py`, and writes `results_baseline.json`, `results_optimized.json`, and `eval/eval_report.json`.

### 4. Run Part C Support Dashboard
```bash
uvicorn support_tool.app:app --reload --port 8000
```
Open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser. On first startup, `support_tool/db.py` automatically seeds `support_tool/support.db` from `orders.csv` (1,000 rows) and `tickets.csv` (80 rows) with SQLite indexes.

---

## Part B: Making Brew Buddy Cheaper and Faster

### Optimization Architecture (`brew_buddy.py`)
1. **Skip the LLM for pure order-status queries:** `is_pure_order_status_query()` detects personal tracking requests (`"My order hasn't arrived."`, `"Where is DB10231?"`, `"mera order kahan hai"`) while excluding damage/refund/policy queries, returning an immediate deterministic handoff (**0 tokens, ~0.00s**).
2. **BM25 Retrieval + Hinglish Query Expansion (`top_k=3`):** Instead of stuffing all 20 `kb/*.md` entries into every prompt, `KBRetriever` expands Hinglish/colloquial terms (`kitne din chalega`, `kaise banaye`) and inflections, sending only the **top 3** matching KB entries alongside a compact system prompt.
3. **Model Routing (`20B` vs. `120B`) + Reasoning Effort Control:** Routine KB lookups route to `openai/gpt-oss-20b` ($0.17/1M in, $0.36/1M out on Groq), while sensitive queries (medical/pregnancy/heart conditions, angry/damaged-item escalations, or low retrieval confidence) route to `openai/gpt-oss-120b` ($0.33/1M in, $0.71/1M out). Using `reasoning_effort="low"` prevents excessive internal reasoning-token spend on simple FAQ answers.
4. **Normalized Response Cache:** `ResponseCache` persists answers keyed by punctuation-stripped lowercase queries (`cache.json`). Benchmarks run with `use_cache=False` so cold-cache savings aren't overstated.

### Cost Formula
Using published Groq per-million-token pricing (`USD_TO_INR = 86.0`):
$$\text{Cost per 1,000 questions (₹)} = \frac{1000}{N} \sum_{i=1}^{N} \left(\frac{\text{in}_i}{10^6} \cdot P_{\text{in}}(m_i) + \frac{\text{out}_i}{10^6} \cdot P_{\text{out}}(m_i)\right) \times 86.0$$

- `openai/gpt-oss-120b`: $0.33 / 1M input, $0.71 / 1M output
- `openai/gpt-oss-20b`: $0.17 / 1M input, $0.36 / 1M output
- `deterministic` / `cache`: ₹0.00

### Baseline vs. Optimized Results (Measured on Groq)
Measured via `python eval/run_eval.py` on all 15 questions in `eval/questions.txt` (cold cache for `brew_buddy.py`). Note: only `brew_buddy.py` sets `reasoning_effort="low"` on `openai/gpt-oss` models, so part of the output-token and latency reduction comes from lower reasoning-token overhead in addition to top-3 BM25 retrieval, 20B/120B routing, and deterministic order-status bypass.

| Version | Avg input tokens | Avg output tokens | Est. cost per 1,000 questions (₹) | Avg latency (s) | Median latency (s) | Good answers (out of 15) |
|---|---:|---:|---:|---:|---:|---:|
| Baseline (`openai/gpt-oss-120b`, full KB) | 1218.5 | 174.2 | ₹45.22 | 2.36 | 0.82 | 14/15 |
| Mine (`brew_buddy.py`, cold cache) | 367.6 | 66.1 | ₹9.85 | 2.62 | 0.50 | 14/15 |

- **Scoring notes & limitations:** Hand-scored **14/15** for both versions judging **facts only** (ignoring reply language/script); both failed Q13 (`"How many days does delivery normally take?"`) by omitting the `1–2 business days` shipping time. On the two Hinglish questions (Q7 and Q8), `brew_buddy.py` replied in English rather than Hinglish (while `baseline.py` replied in Devanagari Hindi).
- **Token & cost reduction:** **69.8% fewer input tokens**, **62.1% fewer output tokens**, and **78.2% lower cost** (₹45.22 → ₹9.85 per 1,000 questions, cold cache).
- **Latency:** Average latency on `brew_buddy.py` (`2.62s`) was slower than `baseline.py` (`2.36s`) because of one `32.96s` retry spike on Q01, although median latency was faster (`0.50s` vs `0.82s`). On repeated/warm-cache queries, `ResponseCache` drops latency to `0.0s` (`0` tokens).

### Bonus: Launching in Dubai (Proposed Multi-Country Design)
See [config/markets.json](config/markets.json) for an example market config file. **Proposed design (not implemented in `brew_buddy.py`):** instead of duplicating all 20 KB files per country, we would split knowledge into:
1. **Shared product & safety KB** (`brewing`, `storage`, `caffeine`, `health-safety`) — universal across India (`IN`) and UAE (`AE`).
2. **Market config (`config/markets.json`)** — stores per-country currency (`INR ₹` vs. `AED`), pricing, delivery SLAs, active promo codes (`BREW15` vs. `DUBAI15`), and supported languages (`["en", "hi-Latn"]` vs. `["en", "ar"]`).

To support Dubai at runtime, we would add an optional `market` parameter to `answer()` that injects the selected market's currency/delivery block from `config/markets.json` alongside the top-3 shared KB entries, instructs the LLM to reply in English or Arabic, and extends `KBRetriever` with Arabic query-expansion synonyms.

---

## Part C: "Where is my order?" Support Tool (`support_tool/`)

### Features Built
- **Realistic 1,000-order & 80-ticket dataset:** `support_tool/seed_data.py` preserves all 4 original orders (`DB10231`–`DB10234`) and 2 original tickets (`T501`–`T502`) and grows them deterministically to 1,000 orders (`orders.csv`) and 80 tickets (`tickets.csv`).
- **Unified Customer Lookup:** Search by **phone number**, **Order ID**, or **AWB**; resolves the customer and displays **all** of their orders sorted **newest first**, highlighting the matched order.
- **Editable Suggested Replies:** Each open ticket shows the customer's latest order and a tailored draft reply based on its status (`packed`, `shipped`, `delivered`, `returned`, with a special escalation draft when `shipped > 7 days`). Support can edit the draft in place and click **Send & Resolve**.
- **Automated Flags & Filters:** Highlights orders **shipped >7 days ago and still not delivered** (`DELAYED >7d`) and customers with **>1 open ticket**, with one-click filter tabs and a dedicated delayed-orders view.

### Scaling Question: What if we had 1 lakh (100,000) orders?
If the tool scanned `orders.csv` linearly on every search (`O(N)` string scan across 100,000 rows), each lookup would read and parse ~10 MB of CSV repeatedly and degrade noticeably under concurrent support agents.

Because this app uses **SQLite** with explicit **B-tree indexes**:
- `orders(order_id PRIMARY KEY)` — `O(log N)` lookup by Order ID
- `idx_orders_phone_created ON orders(customer_phone, created_at DESC)` — `O(log N)` lookup by phone that also returns the customer's orders pre-sorted newest-first without an extra sort pass
- `idx_orders_awb ON orders(awb)` — `O(log N)` lookup by AWB
- `idx_orders_status_created ON orders(status, created_at)` — fast scan of only `status = 'shipped'` orders for the `>7d` flag
- `idx_tickets_phone_status ON tickets(customer_phone, status)` — instant open-ticket counts per customer

Measured on a temporary **100,000-row** SQLite database (with `EXPLAIN QUERY PLAN` confirming `MULTI-INDEX OR` `SEARCH ... USING INDEX` on `idx_orders_phone_created`, `sqlite_autoindex_orders_1`, and `idx_orders_awb`):
- Lookup by `customer_phone`: **0.905 ms** median (max 3.754 ms)
- Lookup by `order_id`: **1.009 ms** median (max 1.445 ms)
- Lookup by `awb` (case-insensitive, uppercased in Python): **0.965 ms** median (max 1.155 ms)

---

## What I'd Do Next With Another Week
1. **Live courier webhook integration (Delhivery/BlueDart):** Replace static CSV status snapshots with live tracking scan events and auto-trigger proactive WhatsApp delay alerts before customers open tickets.
2. **Semantic + BM25 hybrid retrieval & regression CI:** Add a GitHub Action running `eval/run_eval.py` on a 50-question golden set whenever `kb/*.md` or `COMPACT_SYSTEM_PROMPT` changes to catch quality regressions before deploy.
3. **Brew Buddy <-> Support Tool handoff:** When Brew Buddy detects `DB\d+` or an angry leak/refund escalation, automatically look up the order status in SQLite or pre-create a structured ticket in `tickets` with the conversation summary.
