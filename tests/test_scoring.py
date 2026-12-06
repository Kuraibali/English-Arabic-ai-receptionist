import json
from pathlib import Path

from phase0.scoring import char_error_rate, heard, key_term_score, normalize

SCENARIOS = json.loads((Path(__file__).parent.parent / "phase0" / "scenarios.json").read_text(encoding="utf-8"))


def test_normalize_unifies_arabic_forms_and_digits():
    assert normalize("أَرْبَعَة") == normalize("اربعه")
    assert normalize("الإثنين") == normalize("الاثنين")
    assert normalize("١٠٤٢") == "1042"
    assert normalize("AED 50,000.") == "aed 50000"


def test_heard_matches_alternatives_and_spaced_digits():
    assert heard("شقة رقم بي كي ١٠٤٢ في المارينا", ["1042", "ألف واثنين وأربعين"])
    assert heard("PK 10 42 please", ["1042"])
    assert heard("محمد الهاشمي", ["الهاشمي"])
    assert not heard("محمد الهاشمي", ["المنصوري"])


def test_heard_does_not_match_inside_other_words():
    assert not heard("marinade", ["mari"])


def test_heard_allows_arabic_prefixes():
    assert heard("والمارينا حلوة", ["مارينا"])
    assert heard("أبغي شي بالبرشا", ["البرشا"])
    assert heard("في البرشا", ["برشا"])


def test_key_term_score_reports_misses():
    hits, total, missed = key_term_score("viewing in marina at four", [["marina"], ["verma"]])
    assert (hits, total, missed) == (1, 2, ["verma"])


def test_char_error_rate():
    assert char_error_rate("مرحبا", "مرحبا") == 0.0
    assert char_error_rate("abcd", "abxd") == 0.25


def test_scenarios_are_complete():
    assert len(SCENARIOS) == 30
    assert len({s["id"] for s in SCENARIOS}) == 30
    for s in SCENARIOS:
        assert s["caller_lines"], s["id"]
        assert s["expect"]["action"] in {"book", "lead", "info"}, s["id"]
        assert s["expect"]["must_hear"], s["id"]
        # Every expected term must be findable in the script itself, or the test would be unfair.
        script = " ".join(s["caller_lines"])
        for alts in s["expect"]["must_hear"]:
            assert heard(script, alts), f"{s['id']}: {alts} not in its own script"
