"""
brew_buddy.py: Cost- and latency-optimized Brew Buddy assistant.

Optimizations combined:
1. Deterministic bypass for pure order-status / tracking questions (0 LLM tokens).
2. BM25 retrieval + Hinglish synonym expansion (sends top-3 KB entries instead of all 20).
3. Model routing: fast/cheap 8B model for routine KB lookups; 70B model for
   medical/health-safety, angry/complaint tone, or low-confidence matches.
4. Normalized response cache (enabled in production; toggleable for cold-cache eval).
"""

from dataclasses import dataclass
import glob
import json
import os
from pathlib import Path
import re
import time
from typing import Dict, List, Optional, Tuple
import unicodedata

from dotenv import load_dotenv
from groq import Groq
from rank_bm25 import BM25Okapi

load_dotenv()

BIG_MODEL = os.getenv("GROQ_BIG_MODEL", "openai/gpt-oss-120b")
SMALL_MODEL = os.getenv("GROQ_SMALL_MODEL", "openai/gpt-oss-20b")

COMPACT_SYSTEM_PROMPT = """You are Brew Buddy, Daily Brew coffee's friendly assistant.
Answer using ONLY the KB entries below. When a KB entry applies, include EVERY fact, number, temperature, prerequisite, and timeline from that entry—do not skip earlier steps (such as shipping/dispatch time before delivery time, or opened vs. unopened storage).
If the KB lacks the answer, say you are not sure and offer to connect to support.
For pregnancy, heart conditions, or medication questions, state that Daily Brew products are food (not medicine), never give medical advice, and advise consulting a doctor.
{script_rule}

KB:
{kb}"""

# Common Hinglish/colloquial -> English terms to boost BM25 recall without an embedding model.
HINGLISH_SYNONYMS: Dict[str, List[str]] = {
    "kitne": ["how", "many", "days", "long", "price"],
    "kitna": ["how", "much", "caffeine", "mg", "price", "cost"],
    "din": ["days", "last", "shelf", "life", "opened", "delivery"],
    "chalega": ["last", "fresh", "days", "shelf", "opened"],
    "chalta": ["last", "fresh", "days"],
    "kaise": ["how", "make", "brew", "prepare", "stir"],
    "banaye": ["make", "brew", "prepare", "ratio", "stir", "dissolve"],
    "banate": ["make", "brew", "prepare", "stir", "dissolve"],
    "ghar": ["home", "brew"],
    "pe": ["at", "home"],
    "rakhe": ["store", "refrigerated", "fridge", "storage"],
    "rakhna": ["store", "refrigerated", "fridge", "storage"],
    "fridge": ["refrigerated", "storage", "cold"],
    "kahan": ["where", "status", "order"],
    "kaha": ["where", "status", "order"],
    "kab": ["when", "delivery", "ship", "days"],
    "aayega": ["arrive", "delivery", "order", "ship"],
    "aaya": ["arrived", "delivery", "order"],
    "nahi": ["not", "no"],
    "dawai": ["medication", "doctor", "medical"],
    "leaked": ["leaking", "damaged", "broken", "refund", "replacement"],
    "toot": ["broken", "damaged", "replacement"],
    "paise": ["refund", "price", "cost"],
    "wapas": ["refund", "return"],
    "sasta": ["discount", "offer", "code"],
    "chhut": ["discount", "offer", "code"],
    "cancel": ["cancelled", "cancellations"],
    "cancelled": ["cancel", "cancellations"],
    "bottle": ["bottles"],
    "discount": ["code", "offer", "brew15", "first10"],
    "cart": ["order", "orders", "above", "minimum"],
}

ORDER_ID_RE = re.compile(r"\bDB\d{4,}\b", re.IGNORECASE)
ORDER_STATUS_PATTERNS = [
    r"\bwhere\s+is\s+my\s+order\b",
    r"\border\s+hasn['’]?t\s+arrived\b",
    r"\border\s+not\s+arrived\b",
    r"\border\s+not\s+delivered\b",
    r"\btrack\s+(my\s+)?order\b",
    r"\border\s+status\b",
    r"\bmera\s+order\b",
    r"\border\s+(kahan|kaha|kab)\b",
    r"\bhas\s+my\s+order\s+shipped\b",
]
DAMAGE_OR_POLICY_EXCLUSIONS = [
    "leak",
    "leaked",
    "broken",
    "damage",
    "damaged",
    "cancel",
    "how long does delivery",
    "how many days does delivery",
    "shipping fee",
    "cod",
    "refund",
]

MEDICAL_TERMS = {
    "pregnant",
    "pregnancy",
    "heart",
    "medication",
    "medicine",
    "doctor",
    "blood pressure",
    "bp",
    "diabetes",
    "breastfeed",
    "nursing",
    "allergy",
    "dawai",
    "medical",
}

ANGRY_OR_ESCALATION_TERMS = {
    "ridiculous",
    "terrible",
    "worst",
    "scam",
    "pathetic",
    "useless",
    "furious",
    "angry",
    "horrible",
    "never replying",
    "nobody is replying",
    "leaked",
    "broken",
    "damaged",
    "refund",
}

_STOPWORDS = {
    "the", "is", "are", "a", "an", "to", "for", "of", "in", "on", "at",
    "and", "or", "my", "me", "i", "it", "do", "does", "can", "you", "your",
    "with", "from", "how", "what", "when", "if", "our", "we", "this", "that",
}


@dataclass(frozen=True)
class KBEntry:
    entry_id: str
    topic: str
    text: str
    raw: str


def tokenize(text: str, expand_hinglish: bool = False) -> List[str]:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    out: List[str] = []
    for tok in tokens:
        if tok not in _STOPWORDS:
            out.append(tok)
        if expand_hinglish and tok in HINGLISH_SYNONYMS:
            out.extend(HINGLISH_SYNONYMS[tok])
    return out


def load_kb_entries(kb_dir: str = "kb") -> List[KBEntry]:
    entries: List[KBEntry] = []
    for path in sorted(glob.glob(os.path.join(kb_dir, "*"))):
        if not os.path.isfile(path):
            continue
        raw = Path(path).read_text(encoding="utf-8").strip()
        id_match = re.search(r"id:\s*(.+)", raw)
        topic_match = re.search(r"topic:\s*(.+)", raw)
        text_match = re.search(r"text:\s*(.+)", raw, re.DOTALL)
        entry_id = id_match.group(1).strip() if id_match else Path(path).stem
        topic = topic_match.group(1).strip() if topic_match else "general"
        text = " ".join(text_match.group(1).split()) if text_match else raw
        entries.append(KBEntry(entry_id=entry_id, topic=topic, text=text, raw=raw))
    return entries


class KBRetriever:
    """Lightweight BM25 + keyword-overlap retriever over Daily Brew KB entries."""

    def __init__(self, entries: Optional[List[KBEntry]] = None, kb_dir: str = "kb"):
        self.entries = entries if entries is not None else load_kb_entries(kb_dir)
        self.corpus_tokens = [
            tokenize(f"{e.topic} {e.text}", expand_hinglish=False)
            for e in self.entries
        ]
        self.bm25 = BM25Okapi(self.corpus_tokens) if self.corpus_tokens else None

    def search(self, query: str, top_k: int = 3) -> List[Tuple[KBEntry, float]]:
        if not self.entries or self.bm25 is None:
            return []
        q_tokens = tokenize(query, expand_hinglish=True)
        if not q_tokens:
            return [(e, 0.0) for e in self.entries[:top_k]]

        scores = self.bm25.get_scores(q_tokens)
        q_set = set(q_tokens)
        scored: List[Tuple[KBEntry, float]] = []
        for idx, entry in enumerate(self.entries):
            overlap = len(q_set.intersection(self.corpus_tokens[idx]))
            # Small deterministic overlap tie-breaker helps short queries
            combined = float(scores[idx]) + 0.15 * overlap
            scored.append((entry, combined))

        scored.sort(key=lambda pair: pair[1], reverse=True)
        return scored[:top_k]


def is_pure_order_status_query(question: str) -> Optional[str]:
    """
    Returns extracted order ID (or '') if this is a personal order-tracking query
    that can skip the LLM completely; returns None otherwise.
    """
    q_low = question.lower()
    if any(excl in q_low for excl in DAMAGE_OR_POLICY_EXCLUSIONS):
        return None
    id_match = ORDER_ID_RE.search(question)
    matched_pattern = any(re.search(pat, q_low) for pat in ORDER_STATUS_PATTERNS)
    if matched_pattern or id_match:
        return id_match.group(0).upper() if id_match else ""
    return None


def select_model(
    question: str,
    retrieved: List[Tuple[KBEntry, float]],
    big_model: str = BIG_MODEL,
    small_model: str = SMALL_MODEL,
) -> Tuple[str, str]:
    """
    Route sensitive/complex queries to the big model and routine KB lookups to the small model.
    Returns (model_name, routing_reason).
    """
    q_low = question.lower()
    if any(term in q_low for term in MEDICAL_TERMS) or any(
        e.entry_id == "kb-003" and score > 0.5 for e, score in retrieved
    ):
        return big_model, "medical_safety"

    if any(term in q_low for term in ANGRY_OR_ESCALATION_TERMS) or "!!!" in question:
        return big_model, "angry_or_escalation"

    top_score = retrieved[0][1] if retrieved else 0.0
    if top_score < 0.8:
        return big_model, "low_retrieval_confidence"

    return small_model, "routine_kb_lookup"


def detect_script_instruction(question: str) -> str:
    """Return an explicit script-matching instruction based on the input's Unicode letters."""
    has_devanagari = False
    has_arabic = False
    for ch in question:
        if unicodedata.category(ch).startswith("L"):
            name = unicodedata.name(ch, "")
            if "DEVANAGARI" in name:
                has_devanagari = True
            elif "ARABIC" in name:
                has_arabic = True
    if has_devanagari:
        return "SCRIPT RULE: The customer wrote in Devanagari script; reply in Devanagari Hindi."
    if has_arabic:
        return "SCRIPT RULE: The customer wrote in Arabic script; reply in Arabic."
    return (
        "SCRIPT RULE: The customer wrote using Latin letters (A-Z). "
        "You MUST reply using ONLY Latin letters (English or Romanized Hinglish like 'aap', 'din', 'fridge'). "
        "NEVER output Devanagari (अ-ह) or any non-Latin script."
    )


def normalize_cache_key(question: str) -> str:
    normalized = unicodedata.normalize("NFC", question.casefold())
    kept: List[str] = []
    for ch in normalized:
        cat = unicodedata.category(ch)
        # Keep letters (L*), combining/vowel marks (M*), and numbers (N*); treat whitespace as space
        if cat[0] in ("L", "M", "N"):
            kept.append(ch)
        elif ch.isspace():
            kept.append(" ")
    return " ".join("".join(kept).split())


class ResponseCache:
    def __init__(self, path: str = "cache.json"):
        self.path = Path(path)
        self._data: Dict[str, dict] = {}
        if self.path.exists():
            try:
                self._data = json.loads(self.path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                self._data = {}

    def get(self, question: str) -> Optional[dict]:
        key = normalize_cache_key(question)
        if not key:
            return None
        return self._data.get(key)

    def set(self, question: str, value: dict) -> None:
        key = normalize_cache_key(question)
        if not key:
            return
        self._data[key] = value
        self.path.write_text(
            json.dumps(self._data, indent=2, ensure_ascii=False), encoding="utf-8"
        )


_client: Optional[Groq] = None


def _get_client() -> Groq:
    global _client
    if _client is None:
        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            raise RuntimeError(
                "GROQ_API_KEY is not set. Copy .env.example to .env and add your Groq API key."
            )
        _client = Groq(api_key=api_key, max_retries=4, timeout=30.0)
    return _client


def call_llm(system: str, user: str, model: str) -> Tuple[str, int, int]:
    client = _get_client()
    kwargs = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0.2,
        "max_tokens": 350,
    }
    if "gpt-oss" in model:
        kwargs["reasoning_effort"] = "low"
    response = client.chat.completions.create(**kwargs)
    answer_text = (response.choices[0].message.content or "").strip()
    usage = response.usage
    input_tokens = usage.prompt_tokens if usage else 0
    output_tokens = usage.completion_tokens if usage else 0
    return answer_text, input_tokens, output_tokens


_retriever: Optional[KBRetriever] = None
_cache: Optional[ResponseCache] = None


def get_retriever() -> KBRetriever:
    global _retriever
    if _retriever is None:
        _retriever = KBRetriever()
    return _retriever


def get_cache() -> ResponseCache:
    global _cache
    if _cache is None:
        _cache = ResponseCache()
    return _cache


def answer(
    question: str,
    use_cache: bool = True,
    top_k: int = 3,
) -> dict:
    start = time.time()

    if use_cache:
        cached = get_cache().get(question)
        if cached is not None:
            return {
                "question": question,
                "answer": cached["answer"],
                "input_tokens": 0,
                "output_tokens": 0,
                "latency_s": round(time.time() - start, 4),
                "route": "cache_hit",
                "model": "cache",
                "retrieved_ids": cached.get("retrieved_ids", []),
            }

    # 1. Deterministic order-status bypass (0 LLM tokens)
    order_id = is_pure_order_status_query(question)
    if order_id is not None:
        if order_id:
            reply = (
                f"I see you're checking on order {order_id}. "
                "For live tracking and order status updates, I'm handing your request over to our support team—they'll check it right away! "
                "(Note: Daily Brew orders ship in 1–2 business days and deliver in 3–7 business days.)"
            )
        else:
            reply = (
                "I'd be happy to help with your order status! "
                "Please share your Daily Brew order number (for example, DB10231), "
                "and I'll connect you with our support team right away."
            )
        result = {
            "question": question,
            "answer": reply,
            "input_tokens": 0,
            "output_tokens": 0,
            "latency_s": round(time.time() - start, 4),
            "route": "rule_order_status",
            "model": "deterministic",
            "retrieved_ids": ["kb-004"],
        }
        if use_cache:
            get_cache().set(question, result)
        return result

    # 2. Retrieve top-k KB entries
    retrieved = get_retriever().search(question, top_k=top_k)
    kb_snippet = "\n".join(f"[{e.entry_id} | {e.topic}] {e.text}" for e, _ in retrieved)
    retrieved_ids = [e.entry_id for e, _ in retrieved]

    # 3. Route between small and big model
    model, route_reason = select_model(question, retrieved)

    # 4. Call LLM with compact prompt + top-k KB
    script_rule = detect_script_instruction(question)
    system = COMPACT_SYSTEM_PROMPT.format(kb=kb_snippet, script_rule=script_rule)
    text, tok_in, tok_out = call_llm(system, question, model=model)

    result = {
        "question": question,
        "answer": text,
        "input_tokens": tok_in,
        "output_tokens": tok_out,
        "latency_s": round(time.time() - start, 2),
        "route": route_reason,
        "model": model,
        "retrieved_ids": retrieved_ids,
    }
    if use_cache:
        get_cache().set(question, result)
    return result


if __name__ == "__main__":
    questions = [
        q.strip()
        for q in open("eval/questions.txt", encoding="utf-8")
        if q.strip()
    ]
    results = [answer(q, use_cache=False) for q in questions]
    Path("results_optimized.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print("done:", len(results), "questions")
