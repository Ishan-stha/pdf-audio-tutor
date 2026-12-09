"""MP3 export: page ranges, the player's reading rules, voice choice, and joining audio.

The rules are checked without Piper; the end-to-end export skips itself when Piper or its
default voices are not installed.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import export, tts
from app.main import app
from app.models import Book, PageScript, Segment, Speaker


def seg(id: str, lang: str, kind: str, text: str | None = None, speaker: str | None = None, gender=None) -> Segment:
    return Segment(id=id, text=f"text {id}" if text is None else text, lang=lang, kind=kind, style="regular",
                   speaker=speaker, gender=gender, block=0)


# The same page as frontend/scripts/check-logic.ts, so both sides are held to the same answers.
PAGE = [
    seg("h", "en", "heading", "Lesson 1"),
    seg("s1", "fr", "speaker", "Marc:"),
    seg("f1", "fr", "text", "Bonjour !", "Marc"),
    seg("p1", "fr", "phonetic", "bohN-zhoohr"),
    seg("e1", "en", "text", "Hello!", "Marc"),
    seg("blank", "en", "text", "   "),
]


def ids(q):
    return [s.id for s in q]


def test_queue_mirrors_the_player():
    q = lambda mode="all", ph=False: ids(export.build_queue(PAGE, mode, ph, "en", "fr"))  # noqa: E731
    assert q() == ["h", "f1", "e1"]
    assert q(ph=True) == ["h", "f1", "p1", "e1"]
    assert q("target") == ["f1"]
    assert q("base") == ["h", "e1"]
    assert ids(export.build_queue([seg("x", "fr-CA", "text")], "target", False, "en", "fr")) == ["x"]


def test_primary_lang_and_speaker_key():
    assert export.primary_lang(" FR-ca ") == "fr" and export.primary_lang("en_GB") == "en"
    assert export.speaker_key("  Madame Rivet: ") == "madame rivet"


def script(segments, speakers=()) -> PageScript:
    return PageScript(page=0, width=1, height=1, source="text", needs_ocr=False, segments=segments, speakers=list(speakers))


def test_gender_from_segment_then_page_speakers_then_user_correction():
    s = script([], [Speaker(name="Alex", gender="m")])
    assert export.gender_for(seg("a", "fr", "text", "Salut", "Claire", "f"), s, {}) == "f"
    assert export.gender_for(seg("a", "fr", "text", "Salut", " alex "), s, {}) == "m"
    assert export.gender_for(seg("a", "fr", "text", "Salut", "Inconnu"), s, {}) is None
    # The user's correction wins, keyed like speakerRules.speakerKey.
    assert export.gender_for(seg("a", "fr", "text", "Salut", "Alex"), s, {"alex": "f"}) == "f"
    assert export.gender_for(seg("a", "fr", "text", "Salut", "Claire", "f"), s, {"claire": "m"}) == "m"


def test_pick_voice():
    prefs = {"fr": export.LangVoices(f=None, m="fr_FR-upmc-medium-pierre", narrator="m")}
    assert export.pick_voice("fr", "f", {}) == tts.default_voice("fr", "f").id
    assert export.pick_voice("fr", "m", prefs) == "fr_FR-upmc-medium-pierre"
    assert export.pick_voice("fr", None, prefs) == "fr_FR-upmc-medium-pierre"  # narrator is male here
    assert export.pick_voice("en", None, {}) == tts.default_voice("en", "f").id  # narrator defaults to female
    # A character of unknown gender never gets the narrator's voice (PER-43).
    assert export.pick_voice("fr", None, {}, character=True) == tts.default_voice("fr", "m").id
    assert export.pick_voice("fr", None, prefs, character=True) == tts.default_voice("fr", "f").id
    # A choice that is unknown or in another language falls back to the default.
    bad = {"fr": export.LangVoices(f="en_US-kathleen-medium", m="nope")}
    assert export.pick_voice("fr", "f", bad) == tts.default_voice("fr", "f").id
    assert export.pick_voice("fr", "m", bad) == tts.default_voice("fr", "m").id
    assert export.pick_voice("de", "f", {}) is None


BOOK = Book(id="b1", title="T", filename="t.pdf", pages=5, created_at="2026-01-01")


def test_page_lines_assign_voices_like_the_player():
    page = script(
        PAGE + [seg("g", "de", "text", "Guten Tag"), seg("f2", "fr", "text", "Bonsoir", "Julie")],
        [Speaker(name="Marc", gender="m"), Speaker(name="Julie", gender="f")],
    )
    opts = export.ExportOptions(first_page=1, last_page=1)
    lines, skipped = export.page_lines(page, BOOK, opts)
    assert skipped == 1  # no Piper voice speaks German
    assert lines == [
        (tts.default_voice("en", "f").id, "Lesson 1"),  # narrator
        (tts.default_voice("fr", "m").id, "Bonjour !"),  # Marc
        (tts.default_voice("en", "m").id, "Hello!"),  # Marc's translation, English male voice
        (tts.default_voice("fr", "f").id, "Bonsoir"),  # Julie
    ]
    target = export.ExportOptions(first_page=1, last_page=1, mode="target", genders={"marc": "f"})
    assert export.page_lines(page, BOOK, target)[0] == [
        (tts.default_voice("fr", "f").id, "Bonjour !"),
        (tts.default_voice("fr", "f").id, "Bonsoir"),
    ]


def test_page_range():
    assert list(export.page_range(2, 4, 5, limit=10)) == [1, 2, 3]
    assert list(export.page_range(5, 5, 5, limit=10)) == [4]
    for first, last, msg in [(0, 2, "start at 1"), (3, 2, "after"), (1, 6, "5 pages"), (1, 5, "at most 3")]:
        with pytest.raises(ValueError, match=msg):
            export.page_range(first, last, 5, limit=3)


def test_split_long():
    assert export.split_long("  court  ", 50) == ["court"]
    text = "Une phrase assez longue pour le test. " * 20
    parts = export.split_long(text, 100)
    assert all(len(p) <= 100 for p in parts) and " ".join(parts) == text.strip()
    assert "".join(export.split_long("x" * 250, 100)) == "x" * 250


class FakeWriter:
    def __init__(self):
        self.parts: list[tuple[str, float]] = []

    def add(self, pcm: bytes):
        self.parts.append(("audio", len(pcm) / 2 / export.SAMPLE_RATE))

    def pause(self, seconds: float):
        self.parts.append(("pause", seconds))

    def finish(self) -> bytes:
        return b"mp3"


def test_render_puts_short_pauses_between_lines_and_long_ones_between_pages():
    w = FakeWriter()
    one_second = tts.write_wav(export.SAMPLE_RATE, tts.silence(export.SAMPLE_RATE, 1.0))
    assert export.render([[one_second, one_second], [], [one_second]], w, tts.read_wav) == b"mp3"
    assert w.parts == [("audio", 1.0), ("pause", export.SEGMENT_GAP), ("audio", 1.0), ("pause", export.PAGE_GAP), ("audio", 1.0)]


def test_resample():
    pytest.importorskip("numpy")
    pcm = tts.silence(16000, 1.0)
    assert len(export.resample(pcm, 16000)) // 2 == export.SAMPLE_RATE
    assert export.resample(pcm, export.SAMPLE_RATE) is pcm


def test_mp3_writer():
    pytest.importorskip("lameenc")
    w = export.Mp3Writer()
    w.add(tts.silence(export.SAMPLE_RATE, 0.5))
    w.pause(0.5)
    mp3 = w.finish()
    assert w.seconds == pytest.approx(1.0) and len(mp3) > 1000
    assert mp3[0] == 0xFF and mp3[1] & 0xE0 == 0xE0  # MPEG frame sync


# ---------------------------------------------------------------- API

@pytest.fixture()
def book(tmp_store, sample_pdf):
    c = TestClient(app)
    return c, c.post("/api/books", files={"file": ("lesson.pdf", sample_pdf.read_bytes(), "application/pdf")}).json()


def test_export_api_checks_the_range(book, monkeypatch):
    c, b = book
    assert c.post("/api/books/nope/export", json={"first_page": 1, "last_page": 1}).status_code == 404
    r = c.post(f"/api/books/{b['id']}/export", json={"first_page": 2, "last_page": 9})
    assert r.status_code == 400 and "3 pages" in r.json()["detail"]
    assert c.post(f"/api/books/{b['id']}/export", json={"first_page": 0, "last_page": 1}).status_code == 422
    r = c.post(f"/api/books/{b['id']}/export/prepare", json={"first_page": 1, "last_page": 2, "page": 3})
    assert r.status_code == 400
    monkeypatch.setenv("PDF_AUDIO_EXPORT_MAX_PAGES", "2")
    assert c.post(f"/api/books/{b['id']}/export", json={"first_page": 1, "last_page": 3}).status_code == 400


def test_export_api_without_piper(book, monkeypatch):
    monkeypatch.setattr(tts, "piper_command", lambda: None)
    monkeypatch.setattr(tts, "_status", None)
    c, b = book
    r = c.post(f"/api/books/{b['id']}/export", json={"first_page": 1, "last_page": 2})
    assert r.status_code == 503 and "Piper" in r.json()["detail"]


def test_export_mp3_end_to_end(book, tmp_path, monkeypatch):
    pytest.importorskip("lameenc")
    if tts.piper_command() is None or not tts.engine_status(refresh=True)["available"]:
        pytest.skip("Piper is not installed")
    if not all(v.default is False or tts.is_installed(v) for v in tts.VOICES.values()):
        pytest.skip("The default voices are not installed")
    cache = tts.AudioCache(tmp_path / "cache", 50 * 1024 * 1024)
    monkeypatch.setattr(tts, "audio_cache", lambda: cache)
    c, b = book
    body = {"first_page": 1, "last_page": 2, "mode": "target"}
    prep = c.post(f"/api/books/{b['id']}/export/prepare", json={**body, "page": 2}).json()
    assert prep["lines"] > 5 and prep["cached"] < prep["lines"]
    r = c.post(f"/api/books/{b['id']}/export", json=body)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "audio/mpeg" and "p1-2.mp3" in r.headers["content-disposition"]
    assert float(r.headers["x-export-seconds"]) > 10
    assert r.content[0] == 0xFF
