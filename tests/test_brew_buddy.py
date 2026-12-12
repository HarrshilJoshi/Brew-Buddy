from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import brew_buddy  # noqa: E402


def test_load_kb_entries_count_and_fields():
    entries = brew_buddy.load_kb_entries(str(ROOT / "kb"))
    assert len(entries) == 20
    ids = {e.entry_id for e in entries}
    assert {"kb-001", "kb-002", "kb-003", "kb-004", "kb-005", "kb-020"}.issubset(ids)


def test_retriever_english_and_hinglish():
    retriever = brew_buddy.KBRetriever(kb_dir=str(ROOT / "kb"))

    res_brew = [e.entry_id for e, _ in retriever.search("How do I make cold brew at home?", top_k=3)]
    assert "kb-002" in res_brew

    res_hinglish_shelf = [e.entry_id for e, _ in retriever.search("cold brew kitne din chalega?", top_k=3)]
    assert "kb-001" in res_hinglish_shelf

    res_hinglish_brew = [e.entry_id for e, _ in retriever.search("ghar pe cold brew kaise banaye?", top_k=3)]
    assert "kb-002" in res_hinglish_brew

    res_leak = [e.entry_id for e, _ in retriever.search("My cold brew bottle leaked everywhere!", top_k=3)]
    assert "kb-018" in res_leak


def test_order_status_bypass_precision():
    assert brew_buddy.is_pure_order_status_query("My order hasn't arrived.") == ""
    assert brew_buddy.is_pure_order_status_query("Where is my order DB10231?") == "DB10231"
    assert brew_buddy.is_pure_order_status_query("mera order kahan hai") == ""

    # Policy, delivery-time, and damage questions must NOT skip to generic tracking reply
    assert brew_buddy.is_pure_order_status_query("How many days does delivery normally take?") is None
    assert brew_buddy.is_pure_order_status_query("My cold brew bottle leaked everywhere!") is None
    assert brew_buddy.is_pure_order_status_query("Can I cancel my order after it shipped?") is None


def test_model_routing():
    retriever = brew_buddy.KBRetriever(kb_dir=str(ROOT / "kb"))

    med_hits = retriever.search("Is it okay to drink coffee during pregnancy?", top_k=3)
    model, reason = brew_buddy.select_model("Is it okay to drink coffee during pregnancy?", med_hits)
    assert model == brew_buddy.BIG_MODEL
    assert reason == "medical_safety"

    angry_hits = retriever.search("This is ridiculous! My cold brew bottle leaked!", top_k=3)
    model, reason = brew_buddy.select_model("This is ridiculous! My cold brew bottle leaked!", angry_hits)
    assert model == brew_buddy.BIG_MODEL
    assert reason == "angry_or_escalation"

    routine_hits = retriever.search("How much caffeine is in one bottle of cold brew?", top_k=3)
    model, reason = brew_buddy.select_model("How much caffeine is in one bottle of cold brew?", routine_hits)
    assert model == brew_buddy.SMALL_MODEL
    assert reason == "routine_kb_lookup"


def test_deterministic_and_cache_flow(tmp_path, monkeypatch):
    cache_file = tmp_path / "cache.json"
    monkeypatch.setattr(brew_buddy, "_cache", brew_buddy.ResponseCache(str(cache_file)))

    first = brew_buddy.answer("My order hasn't arrived.", use_cache=True)
    assert first["route"] == "rule_order_status"
    assert first["input_tokens"] == 0
    assert "order number" in first["answer"].lower()

    second = brew_buddy.answer("my order hasnt arrived", use_cache=True)
    assert second["route"] == "cache_hit"
    assert second["input_tokens"] == 0


def test_unicode_cache_keys_and_empty_guard(tmp_path):
    k1 = brew_buddy.normalize_cache_key("कोल्ड ब्रू कितने दिन चलेगा?")
    k2 = brew_buddy.normalize_cache_key("घर पर कोल्ड ब्रू कैसे बनाएं?")
    assert k1 != ""
    assert k2 != ""
    assert k1 != k2

    # Ensure vowel marks (matras) are preserved so different Hindi words don't collide
    assert brew_buddy.normalize_cache_key("कि") != brew_buddy.normalize_cache_key("की")

    # Empty / punctuation-only keys must never be cached
    cache = brew_buddy.ResponseCache(str(tmp_path / "cache.json"))
    cache.set("???!!!", {"answer": "bad"})
    assert cache.get("???!!!") is None
    assert cache.get("") is None


def test_detect_script_instruction():
    latin_rule = brew_buddy.detect_script_instruction("cold brew kitne din chalega?")
    assert "ONLY Latin letters" in latin_rule

    dev_rule = brew_buddy.detect_script_instruction("कोल्ड ब्रू कितने दिन चलेगा?")
    assert "Devanagari" in dev_rule and "ONLY Latin" not in dev_rule

    ar_rule = brew_buddy.detect_script_instruction("كم يوم يدوم المشروب؟")
    assert "Arabic" in ar_rule
