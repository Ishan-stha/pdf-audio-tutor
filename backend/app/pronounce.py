"""Pronunciation guides in the reader's own script: "(bohN-zhoohr)" becomes "बोँझुर".

Printed guides are respellings for English readers, and every book has its own. So the new guide is made from
the French phrase before it: French -> IPA (espeak-ng, see helpers/espeak_ipa.py) -> the script's own table.
The printed guide is still useful. Compared by sound with the French, it shows
- which of the words before it it belongs to (one word, or a character's whole turn), or that it fits none, and
- how words are linked, also where espeak gets it wrong: "comment allez-vous" is koh-mahN tah-ley vooh.

Where nothing fits, the page has no entry and the book's own guide stays.
The IPA is kept in pages/<n>.ipa.json next to the page script, so another script only needs another table.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import subprocess
import sys
import threading
import unicodedata
from collections.abc import Callable
from difflib import SequenceMatcher
from pathlib import Path

from . import store, tts
from .models import PageScript, Segment
from .nepali import TILDE, VOWELS, to_nepali
from .parse import GENDER_MARK

SCRIPTS: dict[str, Callable[[str], str | None]] = {"ne": to_nepali}
HELPER = Path(__file__).resolve().parents[1] / "helpers" / "espeak_ipa.py"
VERSION = 1  # raise it when the IPA of the same segments can change, so saved pages are made again
MIN_MATCH = 0.7  # how alike guide and French must sound
MAX_SEGMENTS = 8  # how far back a guide can reach
TIMEOUT = 60
LINKING = ("z", "t", "n")  # what French adds between words: vous‿avez, c’est‿un‿ami


_helper_lock = threading.Lock()  # one helper process at a time: each takes a second of CPU to start


class Unavailable(Exception):
    pass


# ---------------------------------------------------------------- French -> IPA

def available() -> bool:
    return importlib.util.find_spec("piper_tts") is not None


def french_ipa(texts: list[str]) -> list[str]:
    if not texts:
        return []
    if not available():
        raise Unavailable("Nepali pronunciation needs Piper. Run: pip install -r requirements-tts.txt, then restart the server.")
    data = json.dumps([speakable(t) for t in texts]).encode("ascii")
    try:
        r = subprocess.run([sys.executable, str(HELPER)], input=data, capture_output=True,
                           timeout=TIMEOUT, env=tts._child_env(), creationflags=tts._NO_WINDOW)
        out = json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:
        raise Unavailable("The pronunciation helper failed. Please try again.") from e
    if not isinstance(out, list) or len(out) != len(texts):
        raise Unavailable(f"The pronunciation helper failed (exit code {r.returncode}).")
    return [clean_ipa(i) for i in out]


def speakable(text: str) -> str:
    text = re.sub(r"(?<=[-’'])y\b", "i", text, flags=re.I)  # espeak reads the y of "allons-y" as the letter's name
    return re.sub(r"\S*\d\S*\s*\[([^\]\d]+)\]", r"\1", text)  # "Il est 11h15 [onze heures quinze]" says the time once


def clean_ipa(ipa: str) -> str:
    """Only sounds, spaces, and punctuation at the end of words."""
    ipa = unicodedata.normalize("NFD", ipa)
    ipa = re.sub(r"[ˈˌːʲ-]", "", ipa)
    ipa = re.sub(r"[:;]", ",", ipa)
    # espeak leaves out the e of "quatre-vingts", which French keeps between so many consonants
    ipa = re.sub(r"([pbtdkɡfv][ʁl])(?=[pbtdkɡfvszʃʒmn])", r"\1ə", ipa)
    return re.sub(r"\s+", " ", ipa).strip()


# ---------------------------------------------------------------- comparing sounds

# A sound is a consonant, or V for any vowel: guides spell vowels too differently to compare them.
_GUIDE = re.compile(r"(?P<V>(?:ooh|oo|oh|ow|ah|aw|eh|ey|ee|ew|uh|ih|[aeiou])(?-i:N)?)|zh|sh|ny|[a-z]", re.I)  # capital N: nasal
_SAME = {"c": "k", "q": "k", "g": "ɡ", "r": "ʁ", "y": "j", "zh": "ʒ", "sh": "ʃ", "h": ""}


def guide_sounds(guide: str) -> tuple[list[str], set[int]]:
    """The sounds of a printed guide, and which of them begin a syllable (after a space or hyphen)."""
    out: list[str] = []
    begins: set[int] = set()
    end = -1
    for m in _GUIDE.finditer(guide):
        s = m.group().lower()
        if m.start() != end:
            begins.add(len(out))
        end = m.end()
        if m.group("V"):
            out.append("V")
        elif s == "ny":
            out += ["n", "j"]
        elif s == "x":
            out += ["k", "s"]
        elif _SAME.get(s, s):
            out.append(_SAME.get(s, s))
    return out, begins


def word_sounds(word: str) -> list[str]:
    out: list[str] = []
    for i, ch in enumerate(word):
        if ch == "y" and word[i + 1:i + 2] in VOWELS:  # "huit" is printed as weet
            out.append("w")
        elif ch in VOWELS:
            out.append("V")
        elif ch == "ɲ":
            out += ["n", "j"]
        elif ch.isalpha():
            out.append(ch)
    return out


def fit(ipa: str, guide: str) -> str | None:
    """The last words of `ipa` that `guide` spells out, linked the way the guide links them; None if it fits none."""
    words = ipa.split()
    want, begins = guide_sounds(guide)
    if not words or not want:
        return None
    sounds = [word_sounds(w) for w in words]
    best, start = 0.0, 0
    for i in range(len(words)):  # longest first, so it wins a tie
        have = [s for w in sounds[i:] for s in w]
        # ratio() can be no higher than this, so most starts need no comparison
        if 2 * min(len(have), len(want)) / (len(have) + len(want)) <= best:
            continue
        score = SequenceMatcher(None, have, want, autojunk=False).ratio()
        if score > best:
            best, start = score, i
    if best < MIN_MATCH:
        return None
    return " ".join(_link(words[start:], sounds[start:], want, begins))


def _link(words: list[str], sounds: list[list[str]], want: list[str], begins: set[int]) -> list[str]:
    """Where a word meets a vowel, do what the guide does: "vooh zah-vey" moves the z of "vuz ave" to the next word,
    "zhah-beet oh" leaves the t where it is, "koh-mahN tah-ley" adds a t, and a guide without the sound drops it."""
    have = [s for w in sounds for s in w]
    same: dict[int, int] = {}  # position in have -> position in want
    added: dict[int, str] = {}  # position in have -> the one sound the guide has before it
    for op, a, b, c, d in SequenceMatcher(None, have, want, autojunk=False).get_opcodes():
        if op == "equal":
            same.update(zip(range(a, b), range(c, d)))
        elif op == "insert" and d - c == 1:
            added[a] = want[c]
    words, at = list(words), 0
    for i in range(1, len(words)):
        at += len(sounds[i - 1])
        if sounds[i][:1] != ["V"]:
            continue
        last = words[i - 1][-1]
        if last in LINKING and len(words[i - 1]) > 1:
            if at - 1 not in same:
                words[i - 1] = words[i - 1][:-1]
            elif same[at - 1] in begins:
                words[i - 1], words[i] = words[i - 1][:-1], last + words[i]
        elif (last in VOWELS or last == TILDE) and added.get(at) in LINKING:
            words[i] = added[at] + words[i]
    return words


# ---------------------------------------------------------------- a page

def french_before(segments: list[Segment], i: int, target: str) -> str:
    """The French right before segment i, which may be several sentences of one speaker."""
    found: list[str] = []
    j = i - 1
    # a gender mark can stand between the French and its guide
    if j > 0 and segments[j].kind == "text" and segments[j].lang != target and GENDER_MARK.fullmatch(segments[j].text):
        j -= 1
    while j >= 0 and len(found) < MAX_SEGMENTS:
        s = segments[j]
        if s.kind not in ("text", "heading") or s.lang != target or (found and s.speaker != segments[i].speaker):
            break
        text = s.text.strip()
        found.insert(0, text if text.endswith((",", ".", ";", ":", "?", "!", "…")) else text + ",")
        j -= 1
    return " ".join(found)


def _version(page: PageScript) -> str:
    """The IPA is saved by segment id, so it is only good for exactly this page script: a page that is
    read again, by another parser or with OCR, may give the same id to another segment."""
    return f"{VERSION} {hashlib.sha256(page.model_dump_json().encode()).hexdigest()}"


def page_ipa(script: PageScript, target: str) -> dict[str, str]:
    """IPA for each pronunciation guide of the page that fits the French before it: {segment id: IPA}."""
    todo = []
    for i, s in enumerate(script.segments):
        if s.kind == "phonetic" and (french := french_before(script.segments, i, target)):
            todo.append((s, french))
    found = {s.id: fit(ipa, s.text) for (s, _), ipa in zip(todo, french_ipa([f for _, f in todo]))}
    return {k: v for k, v in found.items() if v}


def page_guides(book_id: str, n: int, script_name: str, books: Path | None = None) -> dict[str, str]:
    """The page's pronunciation guides in another script: {segment id: text}."""
    write = SCRIPTS[script_name]
    book = store.get_book(book_id, books)
    if book.target_lang != "fr":
        return {}
    page = store.get_page(book_id, n, books)
    if not any(s.kind == "phonetic" for s in page.segments):
        return {}
    file = store.pdf_path(book_id, books).parent / "pages" / f"{n}.ipa.json"
    version = _version(page)
    ipa = _saved(file, version)
    if ipa is None:
        with _helper_lock:
            ipa = _saved(file, version)  # another request may have made it while we waited
            if ipa is None:
                ipa = page_ipa(page, book.target_lang)
                store.save_json(file, {"version": version, "ipa": ipa})
    return {k: text for k, v in ipa.items() if (text := write(v))}


def _saved(file: Path, version: str) -> dict[str, str] | None:
    hit = store.load_json(file)
    return hit["ipa"] if hit and hit.get("version") == version else None
