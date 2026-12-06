"""Scoring helpers for the Phase 0 tests. Pure Python, no API keys needed.

Arabic speech-to-text output varies in ways that do not matter to us (alef
forms, ta marbuta, diacritics, Arabic-Indic digits). We normalize both the
transcript and the expected terms before comparing, so a provider is only
marked wrong when it actually misheard.
"""

from __future__ import annotations

import re
import unicodedata

_DIACRITICS = re.compile(r"[ً-ٰٟۖ-ۭـ]")  # harakat, superscript alef, tatweel
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_LETTERS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي", "ؤ": "و", "ئ": "ي"})
_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)


def normalize(text: str) -> str:
    """Lowercase, strip punctuation and diacritics, unify Arabic letter forms and digits."""
    text = unicodedata.normalize("NFKC", text or "")
    text = _DIACRITICS.sub("", text)
    text = text.translate(_ARABIC_DIGITS).translate(_LETTERS).lower()
    text = re.sub(r"(?<=\d)[,٬](?=\d{3})", "", text)  # 50,000 -> 50000
    text = _PUNCT.sub(" ", text)
    return " ".join(text.split())


# Arabic attaches "and", "with", "to", "the" to the front of a word: والمارينا, بالبرشا, للمكتب.
_PROCLITICS = r"(?:[وفبلك]?(?:ال|لل)?)"


def heard(transcript: str, alternatives: list[str]) -> bool:
    """True if any alternative spelling of a key term appears in the transcript as whole words."""
    t = normalize(transcript)
    t_nospace = t.replace(" ", "")
    for alt in alternatives:
        a = normalize(alt)
        if not a:
            continue
        if a.isdigit() and a in t_nospace:  # "10 42" still counts as 1042
            return True
        if re.search(rf"(?:^|\s){_PROCLITICS}{re.escape(a)}(?:\s|$)", t):
            return True
    return False


def key_term_score(transcript: str, must_hear: list[list[str]]) -> tuple[int, int, list[str]]:
    """(hits, total, missed terms) for one scenario."""
    missed = [alts[0] for alts in must_hear if not heard(transcript, alts)]
    return len(must_hear) - len(missed), len(must_hear), missed


def char_error_rate(reference: str, hypothesis: str) -> float:
    """Character error rate on normalized text (spaces ignored). 0.0 is perfect."""
    r = normalize(reference).replace(" ", "")
    h = normalize(hypothesis).replace(" ", "")
    if not r:
        return 0.0 if not h else 1.0
    prev = list(range(len(h) + 1))
    for i, rc in enumerate(r, 1):
        cur = [i]
        for j, hc in enumerate(h, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (rc != hc)))
        prev = cur
    return prev[-1] / len(r)
