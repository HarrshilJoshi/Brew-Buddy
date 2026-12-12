# AI Notes


## 3 places where the AI got something wrong

### 1. The cache could mix up different questions
- **What went wrong:** `normalize_cache_key` removed every character outside `a-z0-9`. Questions written fully in Hindi (Devanagari) or Arabic became an empty key, so one customer could get the cached answer to another question.
- **How it was caught:** The second AI review ran the function on Hindi and Arabic input and got `""` for both.
- **Fix:** The key now keeps letters, vowel marks and numbers from any script, and empty keys are never cached. A test covers this.

### 2. Search did not use the indexes as the README claimed
- **What went wrong:** The query used `UPPER(order_id)` and `UPPER(awb)`, which forced SQLite to scan every row. The README still claimed fast indexed lookups.
- **How it was caught:** `EXPLAIN QUERY PLAN` showed a `SCAN`.
- **Fix:** Input is uppercased in Python and `UPPER()` is gone from the SQL. The plan now shows indexed `SEARCH`, with a median of about 1 ms on a temporary 100,000-row database.

### 3. The AI judge reported a perfect score that was wrong
- **What went wrong:** The first live run scored 13/15. After prompt changes, the LLM judge reported 15/15 for both versions, but it had passed answers that missed required facts, such as the 1–2 business day shipping time.
- **How it was caught:** Comparing the raw answers line by line with `eval/expected.md`.
- **Fix:** The judge prompt was made stricter and the final score was checked by hand: 14/15 for both versions. Both still miss the shipping time on the delivery question.

## Other problems found and fixed
- **Sample tickets:** Generated orders were added to the sample customers, so a refund ticket for a returned order got a "your order is packed" reply.
- **README claims:** The Dubai design was described as if it were built, and only average latency was reported.
- **Hinglish:** Latin-letter Hinglish questions got Devanagari replies. A script rule was added.
- **Test isolation:** Default database paths were bound at import time, so tests could touch the real database.

## Remaining limitations
- The two Hinglish questions are now answered in English, not Hinglish.
- The delivery-time answer still leaves out the 1–2 business day shipping time.
- Average latency was slower than the baseline (2.62s vs 2.36s) because of one 32.96s retry. Median latency was faster (0.50s vs 0.82s).
- Prompt changes were made after seeing the test answers, so the score may be optimistic.

## 1 decision I made against the AI's suggestion

- AI's suggestion: score answers with an LLM judge.
- My decision: I report my own hand score and use the judge only as a first check.
- Why: the judge reported 15/15 while some answers were missing required facts.