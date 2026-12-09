"""Neural voices: catalog, validation, cache, downloads and the HTTP API.

Nothing here needs Piper except the last tests, which skip themselves when Piper or the default
voices are not installed (CI installs neither).
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import time

import pytest
from fastapi.testclient import TestClient

from app import tts
from app.main import app

ALLOWED_LICENSES = {"Public domain", "CC0", "CC BY 4.0", "CC BY-SA 4.0"}


@pytest.fixture()
def no_piper(monkeypatch):
    """Behave as if Piper were not installed."""
    monkeypatch.setattr(tts, "piper_command", lambda: None)
    monkeypatch.setattr(tts, "_status", None)


# ---------------------------------------------------------------- catalog

def test_catalog_has_both_genders_for_french_and_english():
    for lang in ("fr", "en"):
        for gender in ("f", "m"):
            v = tts.default_voice(lang, gender)
            assert v is not None and v.lang == lang and v.gender == gender
    defaults = [(v.lang, v.gender) for v in tts.VOICES.values() if v.default]
    assert len(defaults) == len(set(defaults)), "one default per language and gender"


def test_default_voices_are_not_low_quality():
    """fr_FR-gilles-low (16 kHz) stretched short lines to several seconds and has no nasal vowels."""
    for v in tts.VOICES.values():
        if v.default:
            assert v.quality != "low", v.id


def test_catalog_is_pinned_and_permissive():
    assert len(tts.REVISION) == 40 and tts.HF_BASE.startswith("https://huggingface.co/rhasspy/piper-voices/resolve/")
    for v in tts.VOICES.values():
        assert v.license in ALLOWED_LICENSES, v.id
        m = v.model
        assert m.dir.endswith(m.name.split("-", 1)[1].replace("-", "/")), m.name
        assert len(m.onnx_sha256) == 64 and len(m.config_git_sha1) == 40
        assert 10_000_000 < m.onnx_size < 150_000_000
        assert v.id.startswith(m.name)


# ---------------------------------------------------------------- validation

def test_clean_text():
    assert tts.clean_text("  Bonjour\n\tMadame  !\x00 ") == "Bonjour Madame !"
    assert tts.clean_text("[[ zz ]] ça") == "[ zz ] ça"
    assert tts.clean_text("Ça, c'est élégant : un œuf à l'hôtel.") == "Ça, c'est élégant : un œuf à l'hôtel."


def test_check_request():
    voice, text = tts.check_request("fr_FR-siwis-medium", " Où  est la gare ? ")
    assert voice.lang == "fr" and text == "Où est la gare ?"
    with pytest.raises(KeyError):
        tts.check_request("../../etc/passwd", "hi")
    with pytest.raises(tts.BadRequest):
        tts.check_request("fr_FR-siwis-medium", " \n ")
    with pytest.raises(tts.BadRequest):
        tts.check_request("fr_FR-siwis-medium", "a" * (tts.MAX_TEXT + 1))


def test_cache_key():
    v1, v2 = tts.VOICES["fr_FR-upmc-medium-jessica"], tts.VOICES["fr_FR-upmc-medium-pierre"]
    k = tts.cache_key("1.9.0", v1, "Bonjour")
    assert k == tts.cache_key("1.9.0", v1, "Bonjour")
    assert len({k, tts.cache_key("1.9.0", v2, "Bonjour"), tts.cache_key("1.9.1", v1, "Bonjour"),
                tts.cache_key("1.9.0", v1, "Bonjour !")}) == 4


# ---------------------------------------------------------------- WAV and cache

def test_wav_round_trip():
    pcm = b"\x01\x00\xff\x7f" * 100
    rate, back = tts.read_wav(tts.write_wav(16000, pcm))
    assert (rate, back) == (16000, pcm)
    assert tts.wav_seconds(tts.write_wav(22050, tts.silence(22050, 0.5))) == pytest.approx(0.5)


def test_cache_hit_and_lru_eviction(tmp_path):
    cache = tts.AudioCache(tmp_path, max_bytes=10_000)
    blob = b"x" * 3000
    assert cache.get("aa11") is None
    for i, key in enumerate(["aa01", "bb02", "cc03"]):
        cache.put(key, blob)
        os.utime(cache._path(key), (1000 + i, 1000 + i))  # deterministic ages
    assert cache.size() == 9000
    assert cache.get("aa01") == blob  # a hit makes aa01 the most recently used
    cache.put("dd04", blob)  # 12000 > 10000: delete the least recently used until <= 90% (9000)
    assert cache.get("bb02") is None
    assert cache.get("aa01") == blob and cache.get("cc03") == blob and cache.get("dd04") == blob
    assert cache.size() == 9000
    # A fresh instance counts what is on disk.
    assert tts.AudioCache(tmp_path, 10_000).size() == 9000


def test_cache_limit_from_env(monkeypatch):
    monkeypatch.setenv("PDF_AUDIO_TTS_CACHE_MB", "2")
    assert tts.cache_limit_bytes() == 2 * 1024 * 1024
    monkeypatch.delenv("PDF_AUDIO_TTS_CACHE_MB")
    assert tts.cache_limit_bytes() == 500 * 1024 * 1024


# ---------------------------------------------------------------- downloads

class FakeResponse(io.BytesIO):
    def __init__(self, data: bytes, length: int | None = None):
        super().__init__(data)
        self.headers = {} if length is None else {"Content-Length": str(length)}


def _fetch(tmp_path, data: bytes, size: int, digest: str, length: int | None = None, url: str | None = None):
    seen: list[int] = []
    tts._fetch(
        url or tts.HF_BASE + "x/model.onnx", tmp_path / "model.onnx", size,
        lambda _, d: d == digest, seen.append, opener=lambda req, timeout: FakeResponse(data, length),
    )
    return seen


def test_download_verifies_size_and_hash(tmp_path):
    data = os.urandom(5000)
    digest = hashlib.sha256(data).hexdigest()
    assert sum(_fetch(tmp_path, data, 5000, digest, length=5000)) == 5000
    assert (tmp_path / "model.onnx").read_bytes() == data

    for args, msg in [
        ((data, 4000, digest, 5000), "Unexpected download size"),  # Content-Length disagrees
        ((data, 4000, digest), "larger than expected"),  # no Content-Length, too many bytes
        ((data, 6000, digest), "incomplete"),
        ((data, 5000, "0" * 64), "checksum"),
    ]:
        (tmp_path / "model.onnx").unlink(missing_ok=True)
        with pytest.raises(tts.TtsError, match=msg):
            _fetch(tmp_path, *args)
        assert not (tmp_path / "model.onnx").exists() and not (tmp_path / "model.onnx.part").exists()

    with pytest.raises(tts.TtsError, match="outside"):
        _fetch(tmp_path, data, 5000, digest, url="https://example.com/model.onnx")


def test_git_blob_sha1_matches_git():
    # `git hash-object` of a file containing "hello\n"
    assert tts._git_blob_sha1(b"hello\n") == "ce013625030ba8dba906f756967f9e9ca394464a"


# ---------------------------------------------------------------- API without Piper

def test_api_reports_not_available(no_piper):
    c = TestClient(app)
    r = c.get("/api/tts/voices").json()
    assert r["engine"]["available"] is False and "pip install" in r["engine"]["reason"]
    assert {v["lang"] for v in r["voices"]} == {"fr", "en"}
    assert all({"id", "gender", "installed", "license", "source", "install"} <= v.keys() for v in r["voices"])
    assert c.post("/api/tts", json={"voice": "fr_FR-siwis-medium", "text": "Bonjour"}).status_code == 503
    assert c.post("/api/tts/voices/fr_FR-siwis-medium/install").status_code == 503


def test_api_validates_input(no_piper):
    c = TestClient(app)
    assert c.post("/api/tts", json={"voice": "nope", "text": "Bonjour"}).status_code == 404
    assert c.get("/api/tts", params={"voice": "nope", "text": "Bonjour"}).status_code == 404
    assert c.post("/api/tts", json={"voice": "fr_FR-siwis-medium", "text": "   "}).status_code == 400
    long = "a" * (tts.MAX_TEXT + 1)
    assert c.post("/api/tts", json={"voice": "fr_FR-siwis-medium", "text": long}).status_code == 400
    assert c.post("/api/tts", json={"voice": "fr_FR-siwis-medium", "text": "a" * (tts.MAX_TEXT * 4 + 1)}).status_code == 422
    assert c.post("/api/tts/voices/nope/install").status_code == 404


# ---------------------------------------------------------------- with Piper (skipped in CI)

def _need_piper():
    if tts.piper_command() is None:
        pytest.skip("Piper is not installed (pip install -r requirements-tts.txt)")
    st = tts.engine_status(refresh=True)
    if not st["available"]:
        pytest.skip(f"Piper cannot start: {st['reason']}")
    voices = [tts.default_voice("fr", "f"), tts.default_voice("en", "m")]
    if not all(v and tts.is_installed(v) for v in voices):
        pytest.skip("The default voices are not installed (install them in the app's voice settings)")


@pytest.fixture()
def piper(tmp_path, monkeypatch):
    _need_piper()
    cache = tts.AudioCache(tmp_path / "cache", 50 * 1024 * 1024)
    monkeypatch.setattr(tts, "audio_cache", lambda: cache)
    return cache


def test_synthesizes_french_and_english_with_accents(piper):
    fr = tts.synthesize("fr_FR-siwis-medium", "Ça, c'est très élégant : le garçon à côté a mangé un œuf à l'hôtel.")
    assert not fr.cached and 2.5 < tts.wav_seconds(fr.wav) < 8
    # The same sentence garbled the way a wrong text encoding would garble it is much longer:
    # proof that the accents reach Piper intact.
    garbled = "Ça, c'est très élégant : le garçon à côté a mangé un œuf à l'hôtel.".encode().decode("cp1252", "replace")
    assert tts.wav_seconds(tts.synthesize("fr_FR-siwis-medium", garbled).wav) > tts.wav_seconds(fr.wav) * 1.3
    en = tts.synthesize("en_US-joe-medium", "Hello! Order a café crème, then say merci.")
    assert tts.wav_seconds(en.wav) > 1.5


def test_second_request_comes_from_the_cache(piper):
    text = f"Bonjour, test du cache {time.time()}."
    first = tts.synthesize("fr_FR-siwis-medium", text)
    t = time.perf_counter()
    again = tts.synthesize("fr_FR-siwis-medium", "  " + text.replace(" ", "  "))  # same text after cleaning
    assert again.cached and again.wav == first.wav and time.perf_counter() - t < 0.5
    other = tts.synthesize("fr_FR-siwis-medium", "Bonjour, autre phrase.")
    assert piper.size() == len(first.wav) + len(other.wav)


def test_punctuation_only_gives_short_silence(piper):
    out = tts.synthesize("fr_FR-siwis-medium", "...")
    assert 0 < tts.wav_seconds(out.wav) <= 0.2


def test_api_speaks(piper):
    r = TestClient(app).post("/api/tts", json={"voice": "fr_FR-siwis-medium", "text": "Où est la bibliothèque ?"})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav" and r.content[:4] == b"RIFF"
    assert r.headers["x-tts-cache"] in {"hit", "miss"}


@pytest.mark.parametrize("gender", ["f", "m"])
def test_default_french_voices_say_short_lines_at_normal_length(piper, gender):
    """Short dialogue lines stay short (about a second), and nasal vowels reach the voice: bientôt, bien."""
    voice = tts.default_voice("fr", gender)
    if not tts.is_installed(voice):
        pytest.skip(f"{voice.id} is not installed")
    assert "̃" in json.loads(tts.config_path(voice.model).read_text("utf-8"))["phoneme_id_map"]
    for text in ["À bientôt !", "Oui.", "Merci !", "Parfait.", "Très bien."]:
        assert tts.wav_seconds(tts.synthesize(voice.id, text).wav) < 1.8, text
