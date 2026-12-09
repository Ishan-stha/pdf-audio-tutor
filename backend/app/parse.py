"""Turn one PDF page into a page script: an ordered list of segments to speak.

Pipeline
1. extract   characters with font style and position (PyMuPDF "rawdict")
2. runs      group characters into runs of the same style; parentheses become their own run
3. classify  each run gets a kind (text / heading / phonetic / speaker) and a language
4. dialogue  speaker labels ("Marc:") attach the lines after them to a speaker
5. cards     a phrase, its pronunciation guide and its meaning get the same group number
6. segments  merge neighbouring runs that sound the same, split into sentences,
             and keep the boxes each segment covers so the viewer can highlight it
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial

import numpy as np
import pymupdf

from . import lang as L
from .models import PageScript, Segment, Speaker
from .names import guess_gender

PARSER_VERSION = 4  # raise it when the segments of a page can change, so saved pages are read again (store.py)

NAME_WORD = r"[A-ZÀ-Ý][\w’'.\-]*"
# A role after an article is a speaker too: "La serveuse:", "Le boulanger:".
ROLE_ARTICLES = ("Le", "La", "Les", "Un", "Une")
SPEAKER_LABEL = re.compile(
    rf"^\s*({NAME_WORD}(?:\s+{NAME_WORD}){{0,2}}|(?:{'|'.join(ROLE_ARTICLES)})\s+[a-zà-ÿ][\w’'\-]*(?:\s+{NAME_WORD})?)\s*:\s*")
NOT_SPEAKERS = {
    "note", "tip", "remember", "warning", "example", "examples", "answer", "answers", "question", "key",
    "exercise", "chapter", "part", "figure", "table", "source", "audio", "track", "words", "translation",
}
PAGE_NUMBER = re.compile(r"^\s*(?:\d{1,4}|[ivxlcdm]{1,6})\s*$", re.I)
SENTENCE_END = re.compile(r"(?<=[.!?…])[\"”»)]*\s+(?=[\"“«(¿¡]?[A-ZÀ-Ý0-9])")
SENTENCE_MARKS = (".", "!", "?", "…")
ABBREV = re.compile(r"(?:\b(?:Mr|Mrs|Ms|Dr|St|M|Mme|Mlle|Mgr|etc|vs|No|p|pp|e\.g|i\.e|cf)\.)$")

# What dictionaries print next to a word: "l’arrosoir m", "(m/f)", "f pl", and the feminine ending of "grand(e)".
GENDER_MARK = re.compile(r"\W*(?:m|f|mpl|fpl|pl|e)(?:\W+(?:m|f|pl))?\W*")
# The rest of a word list line after the guide: ": to water", "f: barn". No full sentences, which would be an
# explanation, but a full stop may follow a few words.
LISTED_MEANING = re.compile(r"(?:[mf](?:\W+(?:m|f|pl))?)? ?: ?(?:\w[^.!?…]*|[^\W\d_A-ZÀ-Ý][^\s.!?…]*(?: [^\s.!?…]+){0,3}\.)")
MAX_LISTED = 150  # characters


@dataclass
class Char:
    c: str
    bbox: tuple[float, float, float, float] | None  # None for joins we insert between lines
    line: int
    bold: bool
    italic: bool
    size: float
    speaker_label: bool = False


@dataclass
class Run:
    chars: list[Char]
    block: int
    bold: bool
    italic: bool
    heading: bool
    paren: bool = False
    kind: str = "text"
    lang: str = ""
    speaker: str | None = None
    lang_hint: str | None = None  # language found by splitting mixed text (OCR pages have no typography)
    group: int | None = None  # the card it belongs to

    @property
    def text(self) -> str:
        return "".join(ch.c for ch in self.chars)


@dataclass
class Carry:
    """Dialogue state handed from one page to the next."""
    speaker: str | None = None
    genders: dict[str, str | None] = field(default_factory=dict)
    label_size: float | None = None  # type size of the dialogue's speaker labels


def _style(span: dict) -> tuple[bool, bool]:
    font = span["font"].lower()
    bold = bool(span["flags"] & 16) or any(k in font for k in ("bold", "black", "heavy", "semibold"))
    italic = bool(span["flags"] & 2) or "italic" in font or "oblique" in font
    return bold, italic


def _is_garbage(text: str) -> bool:
    """A text layer full of replacement or private-use characters is unreadable."""
    if not text:
        return False
    bad = sum(1 for c in text if c == "�" or 0xE000 <= ord(c) <= 0xF8FF)
    return bad / len(text) > 0.2


def extract_blocks(page: pymupdf.Page) -> tuple[list[list[Char]], float]:
    """Characters per text block, plus the body font size of the page."""
    flags = pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES & ~pymupdf.TEXT_PRESERVE_LIGATURES
    raw = page.get_text("rawdict", flags=flags)
    h = page.rect.height
    sizes: Counter[float] = Counter()
    blocks: list[list[Char]] = []
    line_no = 0
    for b in raw["blocks"]:
        if b.get("type") != 0:
            continue
        chars: list[Char] = []
        for ln in b["lines"]:
            spans = ln["spans"]
            text = "".join(ch["c"] for s in spans for ch in s["chars"])
            if not text.strip():
                continue
            y0, y1 = ln["bbox"][1], ln["bbox"][3]
            # Page numbers in the top or bottom margin are not content.
            if PAGE_NUMBER.match(text) and (y1 < h * 0.09 or y0 > h * 0.91):
                continue
            if chars:
                prev = chars[-1].c
                if prev != "-" and not prev.isspace():
                    chars.append(Char(" ", None, line_no, chars[-1].bold, chars[-1].italic, chars[-1].size))
            for s in spans:
                bold, italic = _style(s)
                for ch in s["chars"]:
                    for c in ch["c"]:  # one Char per code point keeps text and boxes aligned
                        chars.append(Char(c, tuple(ch["bbox"]), line_no, bold, italic, s["size"]))
                        if c.strip():
                            sizes[round(s["size"], 1)] += 1
            line_no += 1
        if chars:
            blocks.append(chars)
    body = sizes.most_common(1)[0][0] if sizes else 10.0
    return blocks, body


def document_body_size(doc: pymupdf.Document, sample: int = 40) -> float:
    """The font size most text in the document uses, from up to `sample` evenly spread pages.

    Measured per document, not per page: a page that is mostly a small-print dialogue box
    would otherwise make its normal text look like headings.
    """
    sizes: Counter[float] = Counter()
    n = doc.page_count
    step = max(1, n // sample)
    for i in range(0, n, step):
        for b in doc[i].get_text("dict")["blocks"]:
            for ln in b.get("lines", []):
                for s in ln["spans"]:
                    sizes[round(s["size"], 1)] += len(s["text"].strip())
    return sizes.most_common(1)[0][0] if sizes else 10.0


OCR_FIXES = [
    (re.compile(r"^l(?=['’](?:m|ll|ve|d)\b)"), "I"),  # "l'm" -> "I'm": l and I look alike
    (re.compile(r"^0(?=[a-zA-Z]{2,})"), "O"),  # "0ui" -> "Oui"
    (re.compile(r"^[/|]$"), "I"),  # a lone "/" or "|" between words is the pronoun I
]


def _fix_ocr_word(word: str) -> str:
    """Correct a few common OCR confusions. Keeps the length, so character boxes stay aligned."""
    for pat, rep in OCR_FIXES:
        word = pat.sub(rep, word)
    return word


_DESC = set("gjpqyç,;")
_ASC = set("bdfhiklt0123456789!?'’/()") | set("ABCDEFGHIJKLMNOPQRSTUVWXYZ")


def _word_size(w) -> float | None:
    """Estimate a word's font size from its box height, allowing for what it reaches.

    A word box spans from the tallest to the lowest glyph: "know" is only x-height tall,
    "Words" adds cap height, "voyage" adds descenders, "À" adds an accent above a capital.
    Dividing by the matching share of the em gives roughly the same size for all of them.
    """
    h = w.bbox[3] - w.bbox[1]
    letters = [c for c in w.text if c.isalnum()]
    if h <= 0 or not letters:
        return None
    accented_cap = any(c.isupper() and c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" for c in letters)
    accented = any(not c.isascii() for c in letters)
    top = 0.95 if accented_cap else 0.74 if (accented or any(c in _ASC for c in w.text)) else 0.52
    bottom = 0.22 if any(c in _DESC for c in w.text) else 0.0
    return h / (top + bottom)


def blocks_from_ocr(ocr_blocks) -> tuple[list[list[Char]], float]:
    """Turn OCR output (blocks > lines > words) into the parser's per-character blocks.

    OCR gives word boxes, not character boxes, so each character takes its word's box;
    highlighting works per line, so that is precise enough. Font size is estimated per word
    from its height. Bold and italic come from the style CNN when it is installed.
    """
    blocks: list[list[Char]] = []
    sizes: list[float] = []
    line_no = 100_000  # keep OCR line ids apart from text-layer ones on the same page
    for b in ocr_blocks:
        chars: list[Char] = []
        for ln in b:
            if not ln:
                continue
            est = [x for x in (_word_size(w) for w in ln) if x]
            size = round(float(np.median(est)), 1) if est else round((max(w.bbox[3] for w in ln) - min(w.bbox[1] for w in ln)) * 0.8, 1)
            sizes.append(size)
            if chars and chars[-1].c != "-":
                chars.append(Char(" ", None, line_no, False, False, size))
            for k, w in enumerate(ln):
                bold, italic = getattr(w, "bold", False), getattr(w, "italic", False)
                if k:
                    prev = ln[k - 1]
                    same = (getattr(prev, "bold", False), getattr(prev, "italic", False)) == (bold, italic)
                    # a space between two words of one style belongs to that style, so a bold
                    # "Madame Durand:" stays one run
                    chars.append(Char(" ", None, line_no, bold and same, italic and same, size))
                chars.extend(Char(c, w.bbox, line_no, bold, italic, size) for c in _fix_ocr_word(w.text))
            line_no += 1
        if chars:
            blocks.append(chars)
    body = float(np.median(sizes)) if sizes else 10.0
    return blocks, body


def _split_by_language(runs: list[Run], langs: tuple[str, ...]) -> list[Run]:
    """Without bold/italic to go on, find where a sentence switches language ("...is Bonjour ! ...")."""
    out: list[Run] = []
    for r in runs:
        if r.paren or r.chars[0].speaker_label or L.letters(r.text) < 12:
            out.append(r)
            continue
        text = r.text
        whole = L.detect(text, langs[0], langs)[0]
        parts = L.split_languages(text, langs)
        # Short pieces ("is Sophie.", "I'm") fool the detector, names especially: they keep the
        # line's language unless the detector is clearly sure (L.detect needs a big margin on short text).
        parts = [(a, b, L.detect(text[a:b], whole, langs)[0] if L.letters(text[a:b]) < 15 else code)
                 for a, b, code in parts]
        merged: list[list] = []
        for a, b, code in parts:
            if merged and merged[-1][2] == code:
                merged[-1][1] = b
            else:
                merged.append([a, b, code])
        if len(merged) <= 1:
            r.lang_hint = merged[0][2] if merged else whole
            out.append(r)
            continue
        # Sections cover words only; give the gaps (spaces, punctuation) to the section before.
        bounds = [p[0] for p in merged[1:]] + [len(r.chars)]
        start = 0
        for (_, _, code), end in zip(merged, bounds):
            out.append(Run(r.chars[start:end], r.block, r.bold, r.italic, r.heading, lang_hint=code))
            start = end
    return out


def _mark_speaker_labels(blocks: list[list[Char]], require_bold: bool = True) -> int:
    """Flag "Name:" at the start of a (bold) line. Returns how many were found."""
    found = 0
    for chars in blocks:
        i = 0
        while i < len(chars):
            # start of a line
            if i == 0 or chars[i].line != chars[i - 1].line:
                j = i
                while j < len(chars) and chars[j].line == chars[i].line:
                    j += 1
                text = "".join(c.c for c in chars[i:j])
                if text.strip() in ROLE_ARTICLES and j < len(chars):
                    # A narrow column breaks a role after its article: "Le" / "boulanger:".
                    k = j
                    while k < len(chars) and chars[k].line == chars[j].line:
                        k += 1
                    joined = text + "".join(c.c for c in chars[j:k])
                    if SPEAKER_LABEL.match(joined):
                        text, j = joined, k
                m = SPEAKER_LABEL.match(text)
                if m and (chars[i].bold or not require_bold) and not any(ch.isdigit() for ch in m.group(1)):
                    name = m.group(1)
                    words = name.split()
                    head = words[1] if words[0] in ROLE_ARTICLES and len(words) > 1 else words[0]
                    if head.lower().strip(".") not in NOT_SPEAKERS and len(name) <= 30:
                        for k in range(i, i + m.end()):
                            chars[k].speaker_label = True
                        found += 1
                i = j
            else:
                i += 1
    return found


def _last_line(run: Run | None) -> int | None:
    if run is None:
        return None
    return next((c.line for c in reversed(run.chars) if c.bbox is not None), None)


def _runs(blocks: list[list[Char]], body: float, heading_ratio: float = 1.12, split_lines: bool = False) -> list[Run]:
    """Group characters into runs of one style.

    split_lines: also start a new run on every line. Used for OCR pages, where there is no
    bold/italic to separate a French line from the pronunciation and translation under it.
    Runs that turn out to sound the same are merged again later.
    """
    runs: list[Run] = []
    for bi, chars in enumerate(blocks):
        cur: Run | None = None
        depth = 0
        for ch in chars:
            heading = ch.size >= body * heading_ratio and ch.c.strip() != ""
            key = (ch.bold, ch.italic, heading, ch.speaker_label)
            starts_paren = ch.c == "(" and depth == 0
            if cur is not None and not starts_paren and depth == 0 and not ch.c.isalnum() and not ch.speaker_label and not cur.chars[-1].speaker_label:
                cur.chars.append(ch)  # punctuation and spaces stay with the run they follow
                continue
            new = (
                cur is None
                or starts_paren
                or (depth == 0 and cur.paren)
                or (depth == 0 and (cur.bold, cur.italic, cur.heading, cur.chars[-1].speaker_label) != key)
                or (split_lines and depth == 0 and ch.bbox is not None and _last_line(cur) not in (None, ch.line))
            )
            if new:
                cur = Run([], bi, ch.bold, ch.italic, heading, paren=starts_paren)
                runs.append(cur)
            cur.chars.append(ch)
            if ch.c == "(":
                depth += 1
            elif ch.c == ")" and depth:
                depth -= 1
    # A run that is only punctuation joins the run before it.
    out: list[Run] = []
    for r in runs:
        if out and out[-1].block == r.block and L.letters(r.text) == 0 and not any(c.speaker_label for c in r.chars):
            out[-1].chars.extend(r.chars)
        else:
            out.append(r)
    return out


def _guide_length(text: str) -> int:
    """How much of plain text after a bold phrase is the phrase's pronunciation guide: all of it, the sentences
    before an English meaning in the same type ("wee, vwah-lah. Yes, there it is."), or nothing (0)."""
    end = 0
    for a, b in _sentences(text):
        if not L.guide_like(text[a:b]):
            break
        end = b
    rest = text[end:]
    if end == 0 or L.letters(rest) == 0:
        return len(text) if end else 0
    # What follows must read as English, not as more of a guide the rules above missed.
    return end if rest.strip()[0].isupper() and L.respell_ratio(rest) < 0.5 else 0


def _classify(runs: list[Run], base: str, target: str, langs: tuple[str, ...]) -> None:
    """Give each run a kind and a language. May split a run in two (a guide and its meaning), so `runs` can grow."""
    prev_lang = None
    i = 0
    while i < len(runs):
        r = runs[i]
        i += 1
        t = r.text.strip()
        if r.chars and r.chars[0].speaker_label:
            r.kind, r.lang = "speaker", target
            continue
        inner = t[1:-1] if r.paren and t.endswith(")") else t
        # Textbooks print guides in plain or light type, never bold.
        score = 0.0 if r.bold else L.phonetic_score(inner)
        after_target = prev_lang == target
        # "(vooh parh-ley)" in regular type right after a French phrase is a pronunciation guide.
        plain_paren_after_target = r.paren and after_target and not r.italic and not r.bold
        if score >= 0.3 or (plain_paren_after_target and (score > 0 or L.respell_ratio(inner) >= 0.5)):
            r.kind, r.lang = "phonetic", target
            continue
        # A guide without brackets, on its own line or after a space, right under a bold phrase. Short guides score
        # too low above: "Pour ce soir." / "poohr suh swahr.", "Et le chat ?" / "ey luh shah?".
        prev = runs[i - 2] if i > 1 else None
        if (prev is not None and prev.bold and prev.kind == "text" and prev.lang == target
                and not (r.paren or r.bold or r.italic or r.heading)):
            cut = _guide_length(r.text)
            if cut:
                if cut < len(r.text):
                    runs.insert(i, Run(r.chars[cut:], r.block, r.bold, r.italic, r.heading))
                    r.chars = r.chars[:cut]
                r.kind, r.lang = "phonetic", target
                continue
        if r.heading:
            r.kind = "heading"
        is_label = inner.rstrip(":").strip().lower() in NOT_SPEAKERS
        prior = target if (r.bold and not r.heading and not is_label) else base
        r.lang = r.lang_hint or L.detect(inner, prior, langs)[0]
        prev_lang = r.lang


def _size(r: Run) -> float:
    sizes = sorted(c.size for c in r.chars if c.bbox is not None)
    return sizes[len(sizes) // 2] if sizes else 0.0


# Narration set this much larger than the speaker labels is not part of the dialogue.
NARRATION_SIZE_RATIO = 1.08
# How much of the story before a speaker's first line is searched for clues to their gender.
SCENE_CHARS = 600


def _dialogue(runs: list[Run], carry: Carry, base: str) -> tuple[str | None, dict[str, str], float | None]:
    """Attach runs to speakers. Returns the speaker at page end, each speaker's scene context and the labels' type size."""
    speaker = carry.speaker
    label_size = carry.label_size
    context: dict[str, str] = {}
    narration: list[str] = []
    for r in runs:
        if r.kind == "speaker":
            speaker = r.text.strip().rstrip(":").strip()
            label_size = _size(r) or label_size
            context.setdefault(speaker, " ".join(narration)[-SCENE_CHARS:])
            continue
        if r.kind == "heading":
            speaker = None
            narration.append(r.text)
            continue
        plain = r.lang == base and not r.italic and r.kind == "text"
        long_narration = plain and L.letters(r.text) >= 80
        # Many books set dialogue in smaller type than the story around it: then a short line of story
        # ("Later, the cat comes back in.") ends the turn too.
        larger = plain and not r.bold and label_size is not None and _size(r) > label_size * NARRATION_SIZE_RATIO
        if long_narration or larger:
            speaker = None
        if speaker:
            r.speaker = speaker
        else:
            narration.append(r.text)
    return speaker, context, label_size


def _phrase_start(runs: list[Run], guide: int, target: str) -> int | None:
    """Index of the first run of the phrase that the guide belongs to, None if there is no phrase right before it."""
    i = guide - 1
    if i > 0 and runs[i].kind == "text" and runs[i].lang != target and GENDER_MARK.fullmatch(runs[i].text):
        i -= 1
    if i < 0 or runs[i].kind not in ("text", "heading") or runs[i].lang != target:
        return None
    own_block = runs[guide].block != runs[i].block
    spelled = L.letters(runs[guide].text)  # a guide has about as many letters as its phrase
    size = L.letters(runs[i].text)
    while i > 0:
        p, r = runs[i - 1], runs[i]
        if (p.kind, p.lang, p.speaker) != (r.kind, r.lang, r.speaker):
            break
        more = L.letters(p.text)
        if p.block != r.block:
            # One guide covers a speaker's whole turn, which can be several blocks. But a speaker stays active after
            # the dialogue ends, so never take more than the guide can spell. A colon ends a label that was not
            # recognized, such as "Le vendeur:".
            end = p.text.rstrip()[-1:]
            if not r.speaker or size + more > spelled * 1.25 or end == ":":
                break
            # A guide next to its phrase is usually complete: "le seau" / "le voisin (luh vwah-zaN)".
            if not own_block and (size > spelled / 2 or end in SENTENCE_MARKS):
                break
        size += more
        i -= 1
    return i if any(L.letters(r.text) for r in runs[i:guide]) else None  # a number or a stray mark is no phrase


def _plain_words(text: str) -> list[str]:
    text = unicodedata.normalize("NFD", text.casefold())
    return L.WORD.findall("".join(c for c in text if not unicodedata.combining(c)))


def _has_guide(runs: list[Run], i: int, base: str, langs: tuple[str, ...]) -> bool:
    """Whether the next run is the pronunciation of run i, which makes run i a phrase."""
    if i + 1 == len(runs) or runs[i + 1].block != runs[i].block:
        return False
    # A short guide can be taken for text, and a short phrase for the base language: "bonne route (bohn rooht)".
    return runs[i + 1].kind == "phonetic" or (runs[i + 1].paren and L.likeliest(runs[i].text, langs) != base)


def _in_base(r: Run, guide: Run, phrase: dict[str, None], base: str, target: str, langs: tuple[str, ...]) -> bool:
    """Whether a run after a guide is in the base language, also if it was taken for something else."""
    if r.kind == "phonetic":
        # "(well-known)" has the hyphen of a guide. A second real guide, "(luh) (lah)", looks like the first.
        if r.paren and r.italic == guide.italic:
            return False
        syllables = L.respell_ratio(r.text.replace("-", " "))
        return syllables == 0 or (syllables <= 0.5 and L.detect(r.text, target, langs)[0] == base)
    if r.lang == base:
        return True
    # A meaning can repeat words of the phrase: "(soufflé)", "(Zoé, where are you?)". The other words decide, without
    # accents, which English keeps in words it has borrowed.
    words = _plain_words(r.text)
    other = [w for w in words if w not in phrase]
    if other:
        return L.likeliest(" ".join(other), langs) == base
    # "(soufflé)" for "le soufflé", but not "(le vélo)" for "le petit vélo"
    return r.paren and bool(words) and (words[0] != next(iter(phrase)) or len(words) == len(phrase))


def _closed(r: Run) -> bool:
    """False for "(mehr-see). ": what follows starts something new."""
    return not r.paren or r.text.rstrip().endswith(")")


def _listed_end(runs: list[Run], i: int) -> int:
    """End of the block if it continues after the guide, at run i, like a line of a word list: ": to water"; else i."""
    text = runs[i - 1].text.rpartition(")")[2]
    end = i
    while end < len(runs) and runs[end].block == runs[i].block:
        text += runs[end].text
        if runs[end].bold or runs[end].heading or len(text) > MAX_LISTED:
            return i
        end += 1
    return end if LISTED_MEANING.fullmatch(" ".join(text.split())) else i


def _meaning_end(runs: list[Run], start: int, guide: int, i: int, in_base: Callable[[Run, Run], bool],
                 base: str, langs: tuple[str, ...]) -> int:
    """End of the meaning that begins at run i, i if there is none. The phrase begins at `start`, its guide at `guide`."""
    if i == len(runs) or runs[i].speaker != runs[i - 1].speaker:
        return i
    first, before = runs[i], runs[i - 1]
    if first.block == runs[start].block and (start == 0 or runs[start - 1].block != first.block):
        end = _listed_end(runs, i)
        if end > i and all(in_base(r, before) for r in runs[i:end]):
            return end

    if first.bold or first.kind not in ("text", "phonetic") or not _closed(before):
        return i
    in_turn = start > 0 and runs[start - 1].kind == "speaker"
    own_block = runs[guide].block != runs[guide - 1].block
    # A new block can only continue a card if the guide has its own block too, or in a turn:
    # in a table, the next cell is the next entry.
    if first.block != before.block and not own_block and not (in_turn and (first.italic or first.paren)):
        return i
    if not first.paren:
        if first.kind != "text" or not ((first.italic and not before.italic) or in_turn):
            return i
        if _has_guide(runs, i, base, langs):
            return i
    if not in_base(first, before):
        return i

    end = i + 1
    open_brackets = first.text.count("[") - first.text.count("]")
    while end < len(runs):
        p, r = runs[end - 1], runs[end]
        if r.block != first.block or r.speaker != first.speaker or r.kind != "text" or r.bold:
            break
        if r.paren:
            more = _closed(p)  # "(How are you?) (formal)"
        elif open_brackets > 0:
            more = True
        else:
            unfinished = in_turn and p.text.rstrip()[-1:] not in SENTENCE_MARKS
            more = not first.paren and (r.italic == first.italic or unfinished)
            if not more and not first.paren and r.text[0].islower():
                return i  # a stressed word in running text: "(mehr-see) *very* often"
        if not more or not in_base(r, before):
            break
        open_brackets += r.text.count("[") - r.text.count("]")
        end += 1
    return end


def _cards(runs: list[Run], base: str, target: str, langs: tuple[str, ...]) -> None:
    """Give the runs of a phrase, its pronunciation guide and its meaning the same group number."""
    group = 0
    i = 0
    while i < len(runs):
        guide = i
        i += 1
        if runs[guide].kind != "phonetic":
            continue
        start = _phrase_start(runs, guide, target)
        if start is None:
            continue
        phrase = dict.fromkeys(_plain_words(" ".join(r.text for r in runs[start:guide])))
        in_base = partial(_in_base, phrase=phrase, base=base, target=target, langs=langs)
        end = _meaning_end(runs, start, guide, i, in_base, base, langs)
        while end == i and i < len(runs) and (runs[i].kind, runs[i].block, runs[i].speaker) == ("phonetic", runs[guide].block, runs[guide].speaker):
            i += 1  # a guide in several runs
            end = _meaning_end(runs, start, guide, i, in_base, base, langs)
        for r in runs[start:end]:
            r.group = group
        for r in runs[i:end]:
            r.kind, r.lang = "text", base
        group += 1
        i = end


def _merge(runs: list[Run]) -> list[Run]:
    out: list[Run] = []
    for r in runs:
        p = out[-1] if out else None
        if p and p.block == r.block and p.kind == r.kind and p.lang == r.lang and p.speaker == r.speaker and p.group == r.group and r.kind != "speaker":
            p.chars.extend(r.chars)
            p.italic = p.italic and r.italic
            p.bold = p.bold and r.bold
        else:
            out.append(r)
    return out


def _sentences(text: str) -> list[tuple[int, int]]:
    spans, start = [], 0
    for m in SENTENCE_END.finditer(text):
        if ABBREV.search(text[start:m.start()].rstrip("\"”»)")):
            continue
        spans.append((start, m.start()))
        start = m.end()
    spans.append((start, len(text)))
    return spans


def _rects(chars: list[Char]) -> list[tuple[float, float, float, float]]:
    by_line: dict[int, list[float]] = {}
    for ch in chars:
        if ch.bbox is None or not ch.c.strip():
            continue
        x0, y0, x1, y1 = ch.bbox
        r = by_line.get(ch.line)
        by_line[ch.line] = [x0, y0, x1, y1] if r is None else [min(r[0], x0), min(r[1], y0), max(r[2], x1), max(r[3], y1)]
    return [tuple(round(v, 1) for v in r) for r in by_line.values()]


def _add_image_text(page: pymupdf.Page, blocks: list[list[Char]]) -> list[list[Char]]:
    """Read text inside large pictures on an otherwise normal page, and slot it in by position."""
    from . import ocr as O

    regions = O.text_images(page)
    if not regions:
        return blocks
    for r in regions:
        found = O.read_page(page, clip=r)
        if sum(len(ln) for b in found for ln in b) < 3:  # a few stray marks are not text
            continue
        extra, _ = blocks_from_ocr(found)
        for eb in extra:
            y = min(c.bbox[1] for c in eb if c.bbox)
            at = next((i for i, b in enumerate(blocks) if min((c.bbox[1] for c in b if c.bbox), default=0) > y), len(blocks))
            blocks.insert(at, eb)
    return blocks


def _speakable(text: str, kind: str) -> str:
    # Brackets are silent when read aloud; dropping them also tidies merged runs like "you.) (formal".
    t = " ".join(text.replace("(", " ").replace(")", " ").split())
    t = re.sub(r"\s+([.,;:!?])", lambda m: m.group(1) if m.group(1) in ".,;" else " " + m.group(1), t)
    t = re.sub(r"([!?…])\s*\.", r"\1", t)
    return t.rstrip(":").strip() if kind == "speaker" else t


def parse_page(
    doc: pymupdf.Document,
    index: int,
    carry: Carry | None = None,
    base: str = "en",
    target: str = "fr",
    body_size: float | None = None,
    ocr: bool = True,
) -> tuple[PageScript, Carry]:
    page = doc[index]
    carry = carry or Carry()
    langs = tuple(sorted({base, target}))
    blocks, page_body = extract_blocks(page)
    body = body_size or page_body
    all_text = "".join(c.c for b in blocks for c in b)
    needs_ocr = L.letters(all_text) < 25 or _is_garbage(all_text)
    source = "text"
    if needs_ocr:
        from . import ocr as O
        found = O.read_page(page) if ocr else []
        blocks, body = blocks_from_ocr(found)
        if L.letters("".join(c.c for b in blocks for c in b)) < 3:
            return PageScript(page=index, width=page.rect.width, height=page.rect.height,
                              source="none", needs_ocr=True, segments=[]), Carry()
        source = "ocr"
    elif ocr:
        blocks = _add_image_text(page, blocks)
    script = PageScript(page=index, width=page.rect.width, height=page.rect.height,
                        source=source, needs_ocr=False, segments=[])

    labels = _mark_speaker_labels(blocks, require_bold=source == "text")
    if labels == 1 and carry.speaker is None:
        # One lone "Name:" on a page with no dialogue running is more likely a label like "Answer:".
        for chars in blocks:
            for ch in chars:
                ch.speaker_label = False
    ocr_page = source == "ocr"
    # OCR font sizes are estimated from line heights (accents make lines taller), so headings need a clearer margin.
    runs = _runs(blocks, body, heading_ratio=1.35 if ocr_page else 1.12, split_lines=ocr_page)
    if ocr_page:
        runs = _split_by_language(runs, langs)
    _classify(runs, base, target, langs)
    end_speaker, context, label_size = _dialogue(runs, carry, base)
    _cards(runs, base, target, langs)
    runs = _merge(runs)

    # Genders: what the scene says about each speaker, then what they say themselves.
    said: dict[str, list[str]] = {}
    for r in runs:
        if r.speaker and r.lang == target and r.kind == "text":
            said.setdefault(r.speaker, []).append(r.text)
    genders = dict(carry.genders)
    speakers: list[Speaker] = []
    for name in dict.fromkeys(r.speaker for r in runs if r.speaker):
        if name in genders and genders[name]:
            g, why = genders[name], "earlier page"
        else:
            g, why = guess_gender(name, context.get(name, ""), said.get(name))
        genders[name] = g
        speakers.append(Speaker(name=name, gender=g, reason=why))
    # "Rivet:" next to "Madame Rivet:" is the same person (only when all speakers of that name agree).
    for s in speakers:
        if s.gender is None:
            same = {g for other, g in genders.items() if g and other != s.name and other.split()[-1] == s.name.split()[-1]}
            if len(same) == 1:
                s.gender = genders[s.name] = same.pop()
                s.reason = "same surname"

    n = 0
    for r in runs:
        text = r.text
        pieces = _sentences(text) if r.kind == "text" else [(0, len(text))]
        for a, b in pieces:
            # trim whitespace but keep char alignment
            while a < b and text[a].isspace():
                a += 1
            while b > a and text[b - 1].isspace():
                b -= 1
            if a >= b or L.letters(text[a:b]) == 0:
                continue
            chars = r.chars[a:b]
            style = ("bold" if r.bold else "") + ("italic" if r.italic else "") or "regular"
            script.segments.append(Segment(
                id=f"p{index}-{n}", text=_speakable(text[a:b], r.kind), lang=r.lang, kind=r.kind,  # type: ignore[arg-type]
                style=style,  # type: ignore[arg-type]
                speaker=r.speaker if r.kind != "speaker" else _speakable(text[a:b], "speaker"),
                gender=genders.get(r.speaker or _speakable(text[a:b], "speaker")),  # type: ignore[arg-type]
                rects=_rects(chars), block=r.block, group=r.group,
            ))
            n += 1
    script.speakers = speakers
    script.end_speaker = end_speaker
    return script, Carry(end_speaker, genders, label_size)
