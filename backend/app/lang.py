"""Language detection and pronunciation-guide detection.

Language comes from an offline detector (lingua) limited to the book's languages.
Short phrases are hard for any detector, so when it isn't confident we fall back on
a prior from the typography: in a language textbook, bold body text is usually the
target language and everything else is the base language.
"""
from __future__ import annotations

import re
from functools import lru_cache

from lingua import IsoCode639_1, Language, LanguageDetectorBuilder

# Letters that only (or almost only) appear in French among the languages we pair it with.
FRENCH_MARKS = re.compile(r"[éèêëàâçùûôîïœÉÈÊÀÇÔ]|(?:\b(?:qu|l|d|j|m|n|s|t|c)['’][a-zàâéèêîôûh])", re.I)
WORD = re.compile(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*", re.U)
# Pronunciation guides mark nasal vowels with a capital N inside a lowercase word: "bohN", "frahN-seh".
NASAL = re.compile(r"[a-z]N(?=$|[^A-Za-z])")


@lru_cache(maxsize=8)
def _detector(codes: tuple[str, ...]):
    langs = [Language.from_iso_code_639_1(getattr(IsoCode639_1, c.upper())) for c in codes]
    return LanguageDetectorBuilder.from_languages(*langs).with_preloaded_language_models().build()


def letters(text: str) -> int:
    return sum(ch.isalpha() for ch in text)


def detect(text: str, prior: str, langs: tuple[str, ...]) -> tuple[str, float]:
    """Return (language code, confidence). Falls back to `prior` when unsure."""
    n = letters(text)
    if n < 3:
        return prior, 0.0
    if "fr" in langs and FRENCH_MARKS.search(text) and prior == "fr":
        return "fr", 1.0
    values = _detector(langs).compute_language_confidence_values(text)
    best = values[0]
    code = best.language.iso_code_639_1.name.lower()
    # Short text needs a clearer win before we overrule the typography.
    need = 0.97 if n < 12 else 0.85 if n < 30 else 0.65
    if code != prior and best.value < need:
        return prior, best.value
    return code, best.value


def likeliest(text: str, langs: tuple[str, ...]) -> str:
    """The detector's best guess, however unsure it is."""
    return _detector(langs).compute_language_confidence_values(text)[0].language.iso_code_639_1.name.lower()


def split_languages(text: str, langs: tuple[str, ...]) -> list[tuple[int, int, str]]:
    """Sections of `text` in different languages: [(start, end, code), ...]."""
    found = _detector(langs).detect_multiple_languages_of(text)
    return [(r.start_index, r.end_index, r.language.iso_code_639_1.name.lower()) for r in found]


# Spellings that respelled pronunciations use a lot and real words rarely end with.
RESPELL = re.compile(r"zh|ooh|ahN|ohN|uhN|aN\b|eh|ey\b|ew\b|uh\b|ah\b|ee|wah")


def respell_ratio(text: str) -> float:
    """Share of words that look like respelled pronunciation ("nehs", "pah", "veel")."""
    words = WORD.findall(text)
    if not words or any(ch.isdigit() for ch in text):
        return 0.0
    return sum(1 for w in words if RESPELL.search(w)) / len(words)


# English words that respellings never use but short English text after a French word does: "to see", "they are".
ENGLISH_WORDS = frozenset("""
a an the and or of to in on at by for from with as is are was be it its this that these those you your he she we
they them his her my our not can will means mean word words
""".split())


def guide_like(text: str) -> bool:
    """Whether text without brackets reads as a respelled pronunciation, also when it is too short to score:
    "poohr suh swahr.", "ey luh shah?", "tew dohr"."""
    words = WORD.findall(text)
    if not words or respell_ratio(text) < 0.5:
        return False
    if sum(1 for w in words if w[0].islower()) < len(words) / 2:  # guides are lowercase: not "AWiley Brand"
        return False
    return not any(p.lower() in ENGLISH_WORDS for w in words for p in re.split(r"[-'’]", w))


def phonetic_score(text: str) -> float:
    """0..1: how much `text` looks like a respelled pronunciation guide."""
    words = WORD.findall(text)
    if not words:
        return 0.0
    hyph = sum(1 for w in words if "-" in w) / len(words)
    nasal = len(NASAL.findall(text))
    lower = sum(1 for w in words if w[0].islower()) / len(words)
    score = hyph * 0.8 + min(nasal, 3) * 0.25
    # Guides are lowercase; real sentences start with capitals.
    if lower < 0.6:
        score *= 0.5
    # Accents and elisions ("n’est-ce", "qu’est-ce") mean real French, which has hyphens too.
    if FRENCH_MARKS.search(text):
        score *= 0.3
    return min(score, 1.0)
