"""Export pages as one MP3, read with Piper voices.

The rules for what is read, and by which voice, mirror the browser player so the file sounds like
the app: frontend/src/player/queue.ts (isPlayable/buildQueue), engine.ts (genderFor) and
speakerRules.ts (the user's gender corrections). Keep them in sync.

One MP3 rather than a zip of per-page files: a range is usually one lesson, which you listen to
straight through, and a single file plays in any phone or car player without unpacking. Pages are
separated by a longer pause so they are still easy to hear.
"""
from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable
from typing import Literal

from pydantic import BaseModel, Field

from .models import Book, PageScript, Segment
from .tts import VOICES, Gender, default_voice

Mode = Literal["all", "target", "base"]

SAMPLE_RATE = 22050  # every voice is resampled to this for the MP3 (only fr_FR-gilles-low is 16 kHz)
BITRATE = 64  # kbit/s mono: clear speech, about 29 MB per hour
SEGMENT_GAP = 0.35  # seconds of silence between lines
PAGE_GAP = 1.2  # and between pages


def max_pages() -> int:
    return max(1, int(os.environ.get("PDF_AUDIO_EXPORT_MAX_PAGES", "30")))


class LangVoices(BaseModel):
    """The user's Piper voices for one language. None means the catalog's default."""
    f: str | None = None
    m: str | None = None
    narrator: Gender = Field("f", description="Voice for lines that belong to no dialogue character")


class ExportOptions(BaseModel):
    first_page: int = Field(ge=1, description="1-based, inclusive")
    last_page: int = Field(ge=1, description="1-based, inclusive")
    mode: Mode = "all"
    read_phonetics: bool = False
    voices: dict[str, LangVoices] = Field(default_factory=dict, description="language code -> voices")
    genders: dict[str, Gender] = Field(default_factory=dict, description="the user's speaker corrections (speakerKey -> gender)")


class PrepareOptions(ExportOptions):
    page: int = Field(ge=1, description="1-based page to synthesize into the cache")


# ---------------------------------------------------------------- rules shared with the player

def primary_lang(code: str) -> str:
    """'fr-FR' / 'FR' / 'fr_CA' -> 'fr'"""
    return re.split(r"[-_]", code.strip().lower())[0]


def is_playable(seg: Segment, mode: Mode, read_phonetics: bool, base_lang: str, target_lang: str) -> bool:
    if seg.kind == "speaker":
        return False
    if seg.kind == "phonetic" and not read_phonetics:
        return False
    if not seg.text.strip():
        return False
    lang = primary_lang(seg.lang)
    if mode == "target" and lang != primary_lang(target_lang):
        return False
    if mode == "base" and lang != primary_lang(base_lang):
        return False
    return True


def build_queue(segments: Iterable[Segment], mode: Mode, read_phonetics: bool, base_lang: str, target_lang: str) -> list[Segment]:
    return [s for s in segments if is_playable(s, mode, read_phonetics, base_lang, target_lang)]


def speaker_key(name: str) -> str:
    return re.sub(r":\s*$", "", name.strip()).lower()


def gender_for(seg: Segment, script: PageScript, overrides: dict[str, Gender]) -> Gender | None:
    """The segment's own gender, else its speaker's on this page; the user's correction wins."""
    name = seg.speaker.strip().lower() if seg.speaker else ""
    detected = seg.gender
    if detected is None and name:
        detected = next((s.gender for s in script.speakers if s.name.strip().lower() == name), None)
    if seg.speaker:
        o = overrides.get(speaker_key(seg.speaker))
        if o:
            return o
    return detected


def pick_voice(lang: str, gender: Gender | None, prefs: dict[str, LangVoices], character: bool = False) -> str | None:
    """Piper voice id for a line: the character's gender, or the narrator's for other lines. A character
    of unknown gender gets the other gender than the narrator, so they never sound like the narrator.
    The user's choice when it is a valid voice for this language, else the default; None when
    there is no Piper voice for the language at all. Same rule as pickNeuralVoice in neural.ts."""
    p = prefs.get(lang) or LangVoices()
    g: Gender = gender or (("m" if p.narrator == "f" else "f") if character else p.narrator)
    chosen = p.f if g == "f" else p.m
    v = VOICES.get(chosen) if chosen else None
    if v and v.lang == lang:
        return v.id
    d = default_voice(lang, g) or default_voice(lang, "m" if g == "f" else "f")
    return d.id if d else None


def page_lines(script: PageScript, book: Book, opts: ExportOptions) -> tuple[list[tuple[str, str]], int]:
    """(voice id, text) for each line the player would read on this page, and how many lines
    were left out because no Piper voice speaks their language."""
    lines: list[tuple[str, str]] = []
    skipped = 0
    for seg in build_queue(script.segments, opts.mode, opts.read_phonetics, book.base_lang, book.target_lang):
        lang = primary_lang(seg.lang)
        gender = gender_for(seg, script, opts.genders) if seg.speaker else None
        voice = pick_voice(lang, gender, opts.voices, character=bool(seg.speaker))
        if voice is None:
            skipped += 1
        else:
            lines.append((voice, seg.text))
    return lines, skipped


def page_range(first: int, last: int, pages: int, limit: int | None = None) -> range:
    """0-based page indexes for a 1-based inclusive range, checked against the book and the cap."""
    limit = max_pages() if limit is None else limit
    if first < 1 or last < 1:
        raise ValueError("Pages start at 1.")
    if first > last:
        raise ValueError("The first page must not be after the last page.")
    if last > pages:
        raise ValueError(f"The book has {pages} pages.")
    if last - first + 1 > limit:
        raise ValueError(f"Export at most {limit} pages at a time.")
    return range(first - 1, last)


def split_long(text: str, max_len: int) -> list[str]:
    """Rarely needed: a line longer than the synthesis limit is cut at sentence ends, then spaces."""
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= max_len:
        return [text] if text else []
    out: list[str] = []
    current = ""
    for piece in re.split(r"(?<=[.!?…])\s+", text):
        while len(piece) > max_len:
            cut = piece.rfind(" ", 0, max_len)
            cut = cut if cut > max_len * 0.4 else max_len
            out.append(piece[:cut].strip())
            piece = piece[cut:].strip()
        if current and len(current) + 1 + len(piece) > max_len:
            out.append(current)
            current = piece
        else:
            current = f"{current} {piece}".strip()
    if current:
        out.append(current)
    return out


# ---------------------------------------------------------------- audio

def resample(pcm: bytes, rate: int, target: int = SAMPLE_RATE) -> bytes:
    """16-bit mono PCM from `rate` to `target` (linear interpolation, fine for speech)."""
    if rate == target or not pcm:
        return pcm
    import numpy as np  # installed with Piper (onnxruntime needs it)

    x = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    n = max(1, round(len(x) * target / rate))
    t = np.linspace(0, len(x) - 1, n, dtype=np.float64)
    y = np.interp(t, np.arange(len(x)), x)
    return np.clip(np.round(y), -32768, 32767).astype("<i2").tobytes()


class Mp3Writer:
    """Collects PCM at SAMPLE_RATE and encodes it to MP3 as it goes (lameenc, no ffmpeg)."""

    def __init__(self) -> None:
        import lameenc

        self.enc = lameenc.Encoder()
        self.enc.set_bit_rate(BITRATE)
        self.enc.set_in_sample_rate(SAMPLE_RATE)
        self.enc.set_channels(1)
        self.enc.set_quality(5)  # 2 = best, 7 = fastest; 5 is plenty for 64 kbit/s speech
        self.out = bytearray()
        self.samples = 0

    def add(self, pcm: bytes) -> None:
        if pcm:
            self.samples += len(pcm) // 2
            self.out += self.enc.encode(pcm)

    def pause(self, seconds: float) -> None:
        self.add(b"\x00\x00" * int(SAMPLE_RATE * seconds))

    def finish(self) -> bytes:
        self.out += self.enc.flush()
        return bytes(self.out)

    @property
    def seconds(self) -> float:
        return self.samples / SAMPLE_RATE


def render(pages: list[list[bytes]], writer: Mp3Writer, read: Callable[[bytes], tuple[int, bytes]]) -> bytes:
    """Join each page's WAV lines with short pauses, and pages with longer ones."""
    first_page = True
    for wavs in pages:
        if not wavs:
            continue
        if not first_page:
            writer.pause(PAGE_GAP)
        first_page = False
        for i, wav in enumerate(wavs):
            if i:
                writer.pause(SEGMENT_GAP)
            rate, pcm = read(wav)
            writer.add(resample(pcm, rate))
    return writer.finish()
