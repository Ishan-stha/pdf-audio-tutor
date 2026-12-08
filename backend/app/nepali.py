"""French sounds (IPA) written in Nepali, so a Nepali reader can say them.

The spellings were reviewed by a fluent Nepali reader (tests/test_pronounce.py has the list). Nepali has no
letters for some French sounds, so a few share one: "deux" and "doux" are both दु. The audio teaches the rest.
"""
from __future__ import annotations

import re
import unicodedata

TILDE = "\u0303"  # nasal vowel, after the vowel's own letter
HALANT = "\u094d"

CONSONANTS = {
    "p": "प", "b": "ब", "t": "त", "d": "द", "k": "क", "ɡ": "ग", "f": "फ", "v": "भ", "s": "स", "z": "ज",
    "ʃ": "श", "ʒ": "झ", "m": "म", "n": "न", "ɲ": "न्य", "ŋ": "ङ", "l": "ल", "ʁ": "र", "j": "य", "w": "व",
    # only in foreign words
    "ɹ": "र", "h": "ह", "ð": "द", "θ": "थ",
}
# sound: (letter on its own, sign after a consonant)
VOWELS = {
    "a": ("आ", "ा"), "ɑ": ("आ", "ा"), "e": ("ए", "े"), "ɛ": ("ए", "े"), "i": ("इ", "ि"), "u": ("उ", "ु"),
    "o": ("ओ", "ो"), "ɔ": ("ओ", "ो"), "ə": ("अ", ""), "œ": ("अ", ""), "ø": ("उ", "ु"), "y": ("यु", "्यु"),
    "ɪ": ("इ", "ि"), "ʊ": ("उ", "ु"), "ɒ": ("ओ", "ो"), "ʌ": ("अ", ""), "ɐ": ("अ", ""), "ɜ": ("अ", ""),
}
NASAL = {"ɛ": ("अ", "")}  # "vin" is भँ, not भेँ; other vowels keep their letter


def _word(word: str) -> str:
    out, after_consonant = "", False
    for i, ch in enumerate(word):
        if ch == TILDE:
            out += "ँ"
        elif ch in VOWELS:
            nasal = word[i + 1:i + 2] == TILDE
            letter, sign = NASAL.get(ch, VOWELS[ch]) if nasal else VOWELS[ch]
            out += sign if after_consonant else letter
            after_consonant = False
        elif ch == "w" and i == 0:  # "oui" is उइ: व at the start is often read as b
            out += "उ"
        elif ch in CONSONANTS:
            out += (HALANT if after_consonant else "") + CONSONANTS[ch]
            after_consonant = True
        else:
            raise KeyError(ch)
    if word.endswith("j"):  # "fille": no vowel after the final y sound
        out += HALANT
    # Nepali writes r + y as in गर्‍यो. The joiner (U+200D) asks for that form.
    return out.replace("र्य", "र्\u200dय")


def to_nepali(ipa: str) -> str | None:
    """Nepali spelling of IPA words, or None if a sound has none. Commas and sentence ends are kept."""
    ipa = unicodedata.normalize("NFD", ipa)
    try:
        text = re.sub(r"[^\s,.?!]+", lambda m: _word(m.group()), ipa)
    except KeyError:
        return None
    return text.replace(".", "।").strip(" ,।") or None
