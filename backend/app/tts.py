"""Neural voices with Piper: offline, free, and optional.

Piper (https://github.com/OHF-Voice/piper1-gpl) is GPL-3.0 and this app is MIT, so the app never
imports it. Each voice runs in Piper's own command-line program, as a child process that reads one
line of text at a time on stdin and writes one WAV file per line (`--output-dir`). The process stays
alive, so the voice model is loaded once (about 3 s) and each line after that costs only synthesis.

data/tts/voices/<model>.onnx(.json)   voice models, downloaded on first use from Hugging Face
data/tts/cache/<ab>/<key>.wav         synthesized audio, keyed by engine version + voice + text
data/tts/pinned/<ab>/<key>.wav        audio that is never deleted (a public demo's sample lesson, see warm.py)
data/tts/tmp/<voice>/                 Piper's output folder (files are read and deleted at once)

Audio is WAV (16-bit mono PCM, 16-22 kHz): the server runs on the same machine as the browser, so
size hardly matters (about 44 kB per second of speech) while latency does, and WAV needs no encoder.
The cache keeps the same PCM, so the MP3 export can join cached lines without decoding anything.
"""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.request
import wave
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from . import store

Gender = Literal["m", "f"]

# ---------------------------------------------------------------- voice catalog

REPO = "rhasspy/piper-voices"
# Pinned commit of the official voice repository: files at this revision never change.
REVISION = "0e65c26a78e9a841beb05f417d0240aca74d38cb"
HF_BASE = f"https://huggingface.co/{REPO}/resolve/{REVISION}/"


@dataclass(frozen=True)
class Model:
    name: str  # "fr_FR-siwis-medium"
    dir: str  # path in the repository, "fr/fr_FR/siwis/medium"
    onnx_size: int
    onnx_sha256: str  # Git LFS object id at REVISION
    config_size: int
    config_git_sha1: str  # git blob id at REVISION
    sample_rate: int

    @property
    def card_url(self) -> str:
        return f"https://huggingface.co/{REPO}/blob/{REVISION}/{self.dir}/MODEL_CARD"


@dataclass(frozen=True)
class Voice:
    id: str
    name: str
    lang: str  # ISO 639-1
    gender: Gender
    quality: str
    license: str
    model: Model
    speaker: int | None = None  # for multi-speaker models
    default: bool = False  # the voice used for this language and gender unless the user picks another


def _m(name: str, size: int, sha256: str, csize: int, csha1: str, rate: int = 22050) -> Model:
    lang, voice, quality = name.split("-")
    return Model(name, f"{lang[:2]}/{lang}/{voice}/{quality}", size, sha256, csize, csha1, rate)


SIWIS = _m("fr_FR-siwis-medium", 63221984, "b1d946fd68d0347155fa59bce0a018924abbef3c1561181db45ca463d83963ef", 6369, "9b726f4bb4a00140ad8e3df20fe84c1adad733aa")
GILLES = _m("fr_FR-gilles-low", 63104526, "5cd711846720e261c2a176f6924c198a7424d0a75dd4b0a5357a5fb9cb739285", 4158, "5645b492bb2275d385fe96a938fd92b092615ee5", 16000)
UPMC = _m("fr_FR-upmc-medium", 76753841, "5fb1f33170653efe62f5d209d7c89743c5402e24e6010cb0b66cd39ec836e315", 6307, "0ce4225cfac5f8531486666d77db5b48d13cac82")
KATHLEEN = _m("en_US-kathleen-medium", 63221984, "173115e17ff8efb7aa895a4957fb0bccf7c6d9048d82f8c5821902a68f959cc3", 6285, "5f3facaa0719f988b8898919e3278d9e9186fc0e")
KRISTIN = _m("en_US-kristin-medium", 63531379, "5849957f929cbf720c258f8458692d6103fff2f0e3d3b19c8259474bb06a18d4", 4968, "e94be84ab0dc3532b4b2b48cbb1f5d4a8746bedd")
LJSPEECH = _m("en_US-ljspeech-medium", 63531379, "6f52a751e2349abe7a76735eb09dc1875298c77ea2342ffd2fef79ff81b87f22", 4972, "73ecdec4f6ab17a437936652dfe3a925bb19e098")
CORI = _m("en_GB-cori-medium", 63221984, "2e0a55e140de672aa19b182602b407607bd2e6c35fc6020c0b1516053c02e995", 6354, "a47e8f7e69350ede18e714dd08c4c96d769b81cf")
JOE = _m("en_US-joe-medium", 63221984, "abf4b998e34045cbd00eaf050de2de620f81ded6eb8b85a24b022a1c2b3f08d2", 6284, "90f6ac5044e52f9353bb80d0dd61839b89d89d26")
MIKE = _m("en_US-mike-medium", 63221984, "6876866e3dfadc7f044bc5e4fbac16c47b5a1e79eaec04e3bb0c2c6e9da8a857", 6282, "13656bfa7766c7d8f5e83cd8f22ee0ade7a08f04")
NORMAN = _m("en_US-norman-medium", 63531379, "b9739443232a80a59c7d18810dd856899bf16a7964725f5ab81ea49b1351cb71", 4968, "64985a9c6620d5522c500dd42224be7998f83f39")
JOHN = _m("en_US-john-medium", 63531379, "789c6c875726e627ddee93d51d8727859abe9c091c3d141591f4b83c2072e988", 4965, "dc2a9b58e311033bb24d6cee2d8ec5be2e8c3c9d")

# Only voices whose model card gives a permissive licence (public domain, CC0, CC BY) or, for the
# second French pair, CC BY-SA. See docs/voices.md for the sources. Not offered: fr_FR-tom (AGPL),
# en_US-ryan / hfc_* (non-commercial), en_GB-alan (all rights reserved), en_US-lessac (Blizzard licence).
VOICES: dict[str, Voice] = {
    v.id: v
    for v in [
        Voice("fr_FR-siwis-medium", "Siwis", "fr", "f", "medium", "CC BY 4.0", SIWIS, default=True),
        Voice("fr_FR-gilles-low", "Gilles", "fr", "m", "low", "CC0", GILLES),
        Voice("fr_FR-upmc-medium-jessica", "Jessica (UPMC)", "fr", "f", "medium", "CC BY-SA 4.0", UPMC, speaker=0),
        Voice("fr_FR-upmc-medium-pierre", "Pierre (UPMC)", "fr", "m", "medium", "CC BY-SA 4.0", UPMC, speaker=1, default=True),
        Voice("en_US-kathleen-medium", "Kathleen", "en", "f", "medium", "CC0", KATHLEEN, default=True),
        Voice("en_US-kristin-medium", "Kristin", "en", "f", "medium", "Public domain", KRISTIN),
        Voice("en_US-ljspeech-medium", "LJ Speech", "en", "f", "medium", "Public domain", LJSPEECH),
        Voice("en_GB-cori-medium", "Cori (British)", "en", "f", "medium", "CC BY 4.0", CORI),
        Voice("en_US-joe-medium", "Joe", "en", "m", "medium", "CC0", JOE, default=True),
        Voice("en_US-mike-medium", "Mike", "en", "m", "medium", "CC0", MIKE),
        Voice("en_US-norman-medium", "Norman", "en", "m", "medium", "Public domain", NORMAN),
        Voice("en_US-john-medium", "John", "en", "m", "medium", "Public domain", JOHN),
    ]
}


def default_voice(lang: str, gender: Gender) -> Voice | None:
    for v in VOICES.values():
        if v.lang == lang and v.gender == gender and v.default:
            return v
    return None


# ---------------------------------------------------------------- paths and settings

ROOT = store.DATA / "tts"  # tests point this at a temporary folder

MAX_TEXT = 2000  # characters per request; the player sends one segment at a time
SYNTH_TIMEOUT = 120.0  # seconds for one line, model load included
MAX_WORKERS = max(1, int(os.environ.get("PDF_AUDIO_TTS_WORKERS", "4")))
# Each Piper process already uses every CPU core, so running several at once is slower overall
# (measured: 14x realtime one at a time, 8x with four voices at once on a 22-thread laptop CPU).
_synth_slots = threading.BoundedSemaphore(max(1, int(os.environ.get("PDF_AUDIO_TTS_PARALLEL", "1"))))


def cache_limit_bytes() -> int:
    return max(1, int(float(os.environ.get("PDF_AUDIO_TTS_CACHE_MB", "500")) * 1024 * 1024))


def voices_dir() -> Path:
    return ROOT / "voices"


def model_path(model: Model) -> Path:
    return voices_dir() / f"{model.name}.onnx"


def config_path(model: Model) -> Path:
    return voices_dir() / f"{model.name}.onnx.json"


def is_installed(voice: Voice) -> bool:
    m = voice.model
    try:
        return model_path(m).stat().st_size == m.onnx_size and config_path(m).stat().st_size == m.config_size
    except OSError:
        return False


class TtsError(Exception):
    """Synthesis failed (Piper crashed, timed out, or wrote nothing)."""


class Unavailable(TtsError):
    """Piper is not installed or cannot start."""


class BadRequest(ValueError):
    pass


class NotInstalled(TtsError):
    pass


# ---------------------------------------------------------------- text

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def clean_text(text: str) -> str:
    """One line of plain text for Piper: no control characters, single spaces.

    Piper reads `[[ ... ]]` as raw phonemes, so double brackets are made single.
    """
    t = _CONTROL.sub(" ", text)
    t = t.replace("[[", "[").replace("]]", "]")
    return re.sub(r"\s+", " ", t).strip()


def check_request(voice_id: str, text: str) -> tuple[Voice, str]:
    voice = VOICES.get(voice_id)
    if voice is None:
        raise KeyError(voice_id)
    clean = clean_text(text)
    if not clean:
        raise BadRequest("There is no text to speak.")
    if len(clean) > MAX_TEXT:
        raise BadRequest(f"The text is too long ({len(clean)} characters; the limit is {MAX_TEXT}).")
    return voice, clean


# ---------------------------------------------------------------- WAV helpers (stdlib only)

def read_wav(data: bytes) -> tuple[int, bytes]:
    """(sample rate, 16-bit mono PCM) from a WAV file."""
    with wave.open(io.BytesIO(data), "rb") as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1:
            raise TtsError("Unexpected WAV format from Piper.")
        return w.getframerate(), w.readframes(w.getnframes())


def write_wav(rate: int, pcm: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def silence(rate: int, seconds: float) -> bytes:
    return b"\x00\x00" * int(rate * seconds)


def wav_seconds(data: bytes) -> float:
    rate, pcm = read_wav(data)
    return len(pcm) / 2 / rate


# ---------------------------------------------------------------- audio cache

class AudioCache:
    """Synthesized audio on disk, with a size cap.

    Least recently used files go first: a hit refreshes the file's mtime, and when the folder
    grows past the cap the oldest files are deleted until it is below 90% of the cap.
    """

    def __init__(self, root: Path, max_bytes: int):
        self.root = root
        self.max_bytes = max_bytes
        self._lock = threading.Lock()
        self._size: int | None = None  # counted on first write

    def _path(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.wav"

    def get(self, key: str) -> bytes | None:
        p = self._path(key)
        try:
            data = p.read_bytes()
        except OSError:
            return None
        try:
            os.utime(p)
        except OSError:
            pass
        return data

    def put(self, key: str, data: bytes) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_bytes(data)
        with self._lock:
            old = p.stat().st_size if p.exists() else 0
            os.replace(tmp, p)
            if self._size is None:
                self._size = self._scan_size()
            else:
                self._size += len(data) - old
            if self._size > self.max_bytes:
                self._evict()

    def _files(self) -> list[Path]:
        return [f for f in self.root.glob("*/*.wav") if f.is_file()] if self.root.exists() else []

    def _scan_size(self) -> int:
        return sum(f.stat().st_size for f in self._files())

    def size(self) -> int:
        with self._lock:
            if self._size is None:
                self._size = self._scan_size()
            return self._size

    def expire(self, before: float) -> None:
        """Delete audio not used since `before` (a time.time() value)."""
        with self._lock:
            for f in self._files():
                try:
                    if f.stat().st_mtime < before:
                        f.unlink()
                except OSError:
                    pass
            self._size = None

    def _evict(self) -> None:
        target = int(self.max_bytes * 0.9)
        entries = []
        for f in self._files():
            try:
                st = f.stat()
                entries.append((st.st_mtime, st.st_size, f))
            except OSError:
                continue
        entries.sort(key=lambda e: e[0])
        total = sum(e[1] for e in entries)
        for _, size, f in entries:
            if total <= target:
                break
            try:
                f.unlink()
                total -= size
            except OSError:
                pass
        self._size = total


_caches: dict[tuple[Path, int], AudioCache] = {}


def audio_cache() -> AudioCache:
    key = (ROOT / "cache", cache_limit_bytes())
    if key not in _caches:
        _caches[key] = AudioCache(*key)
    return _caches[key]


def pin_cache() -> None:
    """Keep everything synthesized so far for good."""
    for f in (ROOT / "cache").glob("*/*.wav"):
        to = ROOT / "pinned" / f.parent.name / f.name
        to.parent.mkdir(parents=True, exist_ok=True)
        os.replace(f, to)
    _caches.clear()


def _find_audio(key: str) -> bytes | None:
    try:
        return (ROOT / "pinned" / key[:2] / f"{key}.wav").read_bytes()
    except OSError:
        return audio_cache().get(key)


def cache_key(engine_version: str, voice: Voice, text: str) -> str:
    """Speed is applied in the browser (playbackRate), so it is not part of the key."""
    ident = [engine_version, voice.id, voice.model.onnx_sha256, voice.speaker, text]
    return hashlib.sha256(json.dumps(ident, ensure_ascii=False).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- the Piper program

def piper_command() -> list[str] | None:
    """How to start Piper's command-line program, or None when it is not installed.

    PDF_AUDIO_PIPER may name a piper executable, e.g. one installed in another Python.
    find_spec() locates the package without importing (running) it.
    """
    exe = os.environ.get("PDF_AUDIO_PIPER")
    if exe:
        return [exe]
    if importlib.util.find_spec("piper_tts") is not None:
        return [sys.executable, "-m", "piper_tts"]
    return None


def _child_env() -> dict[str, str]:
    # Text goes over a pipe; make sure Piper reads it as UTF-8 (é, ç, œ) on Windows too.
    return dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")


_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_ACCESS_VIOLATION = (0xC0000005, -1073741819)

_status_lock = threading.Lock()
_status: dict | None = None
_status_at = 0.0


def engine_status(refresh: bool = False) -> dict:
    """{available, version, reason}. Starting Piper once with --version also checks that its
    native parts (onnxruntime) load. A success is remembered; a failure is retried after 30 s."""
    global _status, _status_at
    with _status_lock:
        if _status and not refresh and (_status["available"] or time.monotonic() - _status_at < 30):
            return _status
        _status = _probe()
        _status_at = time.monotonic()
        return _status


def _probe() -> dict:
    cmd = piper_command()
    if cmd is None:
        return {"available": False, "version": None,
                "reason": "Piper is not installed. Run: pip install -r requirements-tts.txt, then restart the server."}
    try:
        r = subprocess.run(cmd + ["--version"], capture_output=True, timeout=120, env=_child_env(), creationflags=_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"available": False, "version": None, "reason": f"Piper could not be started: {e}"}
    out = (r.stdout or b"").decode("utf-8", "replace").strip()
    err = (r.stderr or b"").decode("utf-8", "replace").strip()
    if r.returncode == 0 and out.lower().startswith("piper"):
        return {"available": True, "version": out.split()[-1], "reason": None}
    reason = f"Piper is installed but failed to start (exit code {r.returncode})."
    if r.returncode in _ACCESS_VIOLATION or "DLL load failed" in err:
        reason += (" onnxruntime could not load. On Windows with Anaconda Python this happens with"
                   " onnxruntime 1.21 or newer: pip install \"onnxruntime<1.21\" (see README).")
    elif err:
        reason += " " + err.splitlines()[-1][:300]
    return {"available": False, "version": None, "reason": reason}


def require_engine() -> str:
    st = engine_status()
    if not st["available"]:
        raise Unavailable(st["reason"])
    return st["version"]


_WROTE = re.compile(r"Wrote (.+\.wav)\s*$")


class _Worker:
    """One Piper process for one voice. Callers hold `lock` around say()."""

    def __init__(self, voice: Voice, cmd: list[str]):
        self.voice = voice
        self.lock = threading.Lock()
        self.out_dir = (ROOT / "tmp" / voice.id).resolve()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        for stale in self.out_dir.glob("*.wav"):
            stale.unlink(missing_ok=True)
        args = cmd + ["-m", str(model_path(voice.model)), "--output-dir", str(self.out_dir)]
        if voice.speaker is not None:
            args += ["-s", str(voice.speaker)]
        self.proc = subprocess.Popen(
            args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            env=_child_env(), creationflags=_NO_WINDOW,
        )
        self.lines: queue.Queue[str | None] = queue.Queue()
        self.log: list[str] = []
        threading.Thread(target=self._read, name=f"piper-{voice.id}", daemon=True).start()

    def _read(self) -> None:
        assert self.proc.stderr is not None
        for raw in self.proc.stderr:
            self.lines.put(raw.decode("utf-8", "replace").rstrip())
        self.lines.put(None)

    def alive(self) -> bool:
        return self.proc.poll() is None

    def say(self, text: str, timeout: float = SYNTH_TIMEOUT) -> bytes:
        if not self.alive():
            raise TtsError("Piper stopped.")
        assert self.proc.stdin is not None
        try:
            self.proc.stdin.write(text.encode("utf-8") + b"\n")
            self.proc.stdin.flush()
        except OSError as e:
            raise TtsError(f"Piper stopped: {e}") from e
        deadline = time.monotonic() + timeout
        while True:
            try:
                line = self.lines.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                raise TtsError(f"Piper took longer than {timeout:.0f} s.") from None
            if line is None:
                tail = " ".join(self.log[-3:])[-300:]
                raise TtsError(f"Piper stopped (exit code {self.proc.poll()}). {tail}".strip())
            m = _WROTE.search(line)
            if not m:
                self.log = (self.log + [line])[-20:]
                continue
            path = Path(m.group(1)).resolve()
            if path.parent != self.out_dir:  # only ever read Piper's own output folder
                raise TtsError("Piper wrote to an unexpected place.")
            try:
                return path.read_bytes()
            finally:
                path.unlink(missing_ok=True)

    def close(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()


_pool_lock = threading.Lock()
_workers: OrderedDict[str, _Worker] = OrderedDict()


def _worker(voice: Voice) -> _Worker:
    """The running Piper process for this voice; starts one (and stops the least recently used
    one beyond MAX_WORKERS) when needed."""
    cmd = piper_command()
    if cmd is None:
        raise Unavailable("Piper is not installed.")
    with _pool_lock:
        w = _workers.get(voice.id)
        if w and w.alive():
            _workers.move_to_end(voice.id)
            return w
        if w:
            w.close()
        w = _Worker(voice, cmd)
        _workers[voice.id] = w
        while len(_workers) > MAX_WORKERS:
            _, old = _workers.popitem(last=False)
            if not old.lock.locked():
                old.close()
            else:  # busy: let it finish; it is no longer handed out and exits when its stdin closes
                threading.Thread(target=lambda o=old: (o.lock.acquire(), o.close()), daemon=True).start()
        return w


def shutdown() -> None:
    with _pool_lock:
        for w in _workers.values():
            w.close()
        _workers.clear()


# ---------------------------------------------------------------- synthesis

@dataclass
class Synth:
    wav: bytes
    cached: bool


def cached(voice_id: str, text: str) -> Synth | None:
    """The line's audio if it has been made before, without waiting for Piper."""
    voice, clean = check_request(voice_id, text)
    hit = _find_audio(cache_key(require_engine(), voice, clean)) if is_installed(voice) else None
    return None if hit is None else Synth(hit, True)


def synthesize(voice_id: str, text: str) -> Synth:
    """WAV audio for one line, from the cache when possible."""
    voice, clean = check_request(voice_id, text)
    version = require_engine()
    if not is_installed(voice):
        raise NotInstalled(f"The voice {voice.name} is not installed yet.")
    cache = audio_cache()
    key = cache_key(version, voice, clean)
    hit = _find_audio(key)
    if hit is not None:
        return Synth(hit, True)
    for attempt in (1, 2):
        w = _worker(voice)
        with w.lock:
            hit = cache.get(key)  # another request may have made it while we waited
            if hit is not None:
                return Synth(hit, True)
            try:
                with _synth_slots:
                    wav = w.say(clean)
                break
            except TtsError:
                w.close()  # a crashed or stuck process is replaced on the next call
                if attempt == 2:
                    raise
    rate, pcm = read_wav(wav)
    if not pcm:  # text with nothing to say ("...") gives an empty file; players want some audio
        wav = write_wav(rate, silence(rate, 0.1))
    cache.put(key, wav)
    return Synth(wav, False)


# ---------------------------------------------------------------- downloads

@dataclass
class InstallState:
    state: Literal["idle", "downloading", "error"] = "idle"
    received: int = 0
    total: int = 0
    error: str | None = None
    thread: threading.Thread | None = field(default=None, repr=False)

    def public(self) -> dict:
        return {"state": self.state, "received": self.received, "total": self.total, "error": self.error}


_installs: dict[str, InstallState] = {}
_install_lock = threading.Lock()
CHUNK = 1 << 16


def _git_blob_sha1(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _fetch(url: str, dest: Path, size: int, check: Callable[[bytes, str], bool], progress: Callable[[int], None],
           opener: Callable[..., object] = urllib.request.urlopen) -> None:
    """Download url to dest, refusing anything that is not exactly `size` bytes with the right hash."""
    if not url.startswith(HF_BASE):
        raise TtsError("Refusing to download from outside the pinned voice repository.")
    req = urllib.request.Request(url, headers={"User-Agent": "pdf-audio-tutor"})
    part = dest.with_name(dest.name + ".part")
    sha256 = hashlib.sha256()
    buf = bytearray() if size < 1_000_000 else None  # small files are checked by git blob id
    got = 0
    try:
        with opener(req, timeout=30) as res, open(part, "wb") as out:  # type: ignore[attr-defined]
            length = res.headers.get("Content-Length")
            if length is not None and int(length) != size:
                raise TtsError(f"Unexpected download size for {dest.name}: {length} bytes, expected {size}.")
            while chunk := res.read(CHUNK):
                got += len(chunk)
                if got > size:
                    raise TtsError(f"{dest.name} is larger than expected.")
                sha256.update(chunk)
                if buf is not None:
                    buf.extend(chunk)
                out.write(chunk)
                progress(len(chunk))
        if got != size:
            raise TtsError(f"{dest.name} is incomplete ({got} of {size} bytes).")
        if not check(bytes(buf) if buf is not None else b"", sha256.hexdigest()):
            raise TtsError(f"{dest.name} failed its checksum.")
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)


def _download_model(model: Model, st: InstallState) -> None:
    voices_dir().mkdir(parents=True, exist_ok=True)

    def bump(n: int) -> None:
        st.received += n

    base = HF_BASE + model.dir + "/"
    _fetch(base + f"{model.name}.onnx.json", config_path(model), model.config_size,
           lambda data, _: _git_blob_sha1(data) == model.config_git_sha1, bump)
    _fetch(base + f"{model.name}.onnx", model_path(model), model.onnx_size,
           lambda _, digest: digest == model.onnx_sha256, bump)


def install_state(voice: Voice) -> dict:
    st = _installs.get(voice.model.name)
    if is_installed(voice):
        return {"state": "installed", "received": voice.model.onnx_size, "total": voice.model.onnx_size, "error": None}
    return st.public() if st else InstallState().public()


def install(voice_id: str) -> dict:
    """Start downloading a voice in the background (no-op when installed or already downloading)."""
    voice = VOICES.get(voice_id)
    if voice is None:
        raise KeyError(voice_id)
    model = voice.model
    with _install_lock:
        if is_installed(voice):
            return install_state(voice)
        st = _installs.get(model.name)
        if st and st.state == "downloading":
            return st.public()
        st = InstallState("downloading", 0, model.onnx_size + model.config_size)
        _installs[model.name] = st

        def run() -> None:
            try:
                _download_model(model, st)
                st.state = "idle"
            except Exception as e:  # network errors, checksum failures, disk full
                st.state, st.error = "error", str(e) or e.__class__.__name__

        st.thread = threading.Thread(target=run, name=f"install-{model.name}", daemon=True)
        st.thread.start()
        return st.public()


def voice_list(installed_only: bool = False) -> dict:
    return {
        "engine": {"name": "piper", **engine_status()},
        "max_text": MAX_TEXT,
        "voices": [
            {
                "id": v.id,
                "name": v.name,
                "lang": v.lang,
                "gender": v.gender,
                "quality": v.quality,
                "license": v.license,
                "source": v.model.card_url,
                "size_bytes": v.model.onnx_size + v.model.config_size,
                "default": v.default,
                "installed": is_installed(v),
                "install": install_state(v),
            }
            for v in VOICES.values()
            if not installed_only or is_installed(v)
        ],
    }
