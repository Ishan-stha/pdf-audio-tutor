"""Running the app as a public demo (PDF_AUDIO_HOSTED=1). Off by default: on your own computer
nothing here applies.

- Every browser has its own library. The browser makes a random secret, keeps it in localStorage and
  sends it as X-Session; books live in a folder named after the secret's hash. A header rather than a
  cookie, because the demo may run inside an iframe, where browsers block cookies.
- Books are deleted after KEEP_HOURS without use, and so is the audio made from them.
- Uploads are capped (size, pages, books per visitor, total disk).
- Slow work has a fixed number of places and a short queue. When both are full the visitor is told to
  try again, instead of every thread of the server waiting.
"""
from __future__ import annotations

import hashlib
import ipaddress
import os
import re
import shutil
import threading
import time
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from anyio import to_thread
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from . import export, ocr, store, tts

SOURCE_URL = "https://github.com/Ishan-stha/pdf-audio-tutor"
MB = 1024 * 1024
_TOKEN = re.compile(r"[A-Za-z0-9_-]{32,128}")
_GA_ID = re.compile(r"G-[A-Z0-9]{4,20}")
_SWEEP_SECONDS = 600


def enabled() -> bool:
    return os.environ.get("PDF_AUDIO_HOSTED", "").strip().lower() in ("1", "true", "yes", "on")


def _number(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


def max_upload_mb() -> int:
    return int(_number("PDF_AUDIO_MAX_UPLOAD_MB", 50 if enabled() else 200))


def max_book_pages() -> int:
    return int(_number("PDF_AUDIO_MAX_BOOK_PAGES", 1000))


def max_books() -> int:
    return int(_number("PDF_AUDIO_MAX_BOOKS", 5))


def max_disk_mb() -> float:
    return _number("PDF_AUDIO_MAX_DISK_MB", 10_000)


def keep_hours() -> float:
    return _number("PDF_AUDIO_KEEP_HOURS", 3)


def ga_id() -> str | None:
    """Google Analytics Measurement ID (PDF_AUDIO_GA_ID). Only a public demo has one."""
    value = os.environ.get("PDF_AUDIO_GA_ID", "").strip().upper()
    return value if enabled() and _GA_ID.fullmatch(value) else None


def config() -> dict:
    """What the interface needs to know about this server."""
    on = enabled()
    return {
        "hosted": on,
        "max_upload_mb": max_upload_mb(),
        "export_max_pages": export.max_pages(),
        "max_books": max_books() if on else None,
        "keep_hours": keep_hours() if on else None,
        "source_url": SOURCE_URL,
        "ga_id": ga_id(),
    }


# ---------------------------------------------------------------- one library per browser

def sessions_dir() -> Path:
    return store.DATA / "sessions"


def shelf(token: str | None) -> Path:
    """The books folder of the browser that sent this secret."""
    if not token or not _TOKEN.fullmatch(token):
        raise HTTPException(401, "This browser has no session yet. Reload the page and try again.")
    return sessions_dir() / hashlib.sha256(token.encode()).hexdigest() / "books"


def disk_used_mb() -> float:
    total = 0
    for pdf in sessions_dir().glob("*/books/*/book.pdf"):
        try:
            total += pdf.stat().st_size
        except OSError:  # deleted meanwhile
            pass
    return total / MB


def check_room(books: Path, incoming_bytes: int, sample_name: str) -> None:
    own = [b for b in store.list_books(books) if b.filename != sample_name]
    if len(own) >= max_books():
        raise HTTPException(409, f"The demo keeps up to {max_books()} PDFs per visitor. Delete one to upload another.")
    if disk_used_mb() + incoming_bytes / MB > max_disk_mb():
        raise HTTPException(503, "The demo's disk is full right now. Please try again later, or try the sample lesson.")


def sweep(now: float | None = None) -> int:
    """Delete books nobody has opened for KEEP_HOURS, and audio that old. Returns how many books went."""
    oldest = (time.time() if now is None else now) - keep_hours() * 3600
    gone = 0
    for d in list(sessions_dir().glob("*/books/*")):
        meta = d / "meta.json"  # store touches it whenever the book is used
        try:
            if (meta if meta.exists() else d).stat().st_mtime < oldest:
                shutil.rmtree(d, ignore_errors=True)
                gone += 1
        except OSError:
            continue
    for session in list(sessions_dir().glob("*")):
        for folder in (session / "books", session):
            try:
                if folder.stat().st_mtime < oldest:
                    folder.rmdir()  # only succeeds when empty
            except OSError:
                pass
    tts.audio_cache().expire(oldest)
    return gone


_stop = threading.Event()


def start() -> None:
    _stop.clear()
    to_thread.current_default_thread_limiter().total_tokens = THREADS
    threading.Thread(target=ocr.engine, name="load-ocr", daemon=True).start()  # seconds, so not on a visitor's first scan

    def run() -> None:
        while not _stop.wait(_SWEEP_SECONDS):
            try:
                sweep()
            except Exception as e:  # keep sweeping: old uploads must not pile up
                print(f"sweep failed: {e!r}", flush=True)

    threading.Thread(target=run, name="sweeper", daemon=True).start()


def stop() -> None:
    _stop.set()


# ---------------------------------------------------------------- sharing a small server

class Gate:
    """`places` requests of one kind at a time, with `queue` more waiting up to `wait` seconds. Together the
    gates hold fewer threads than the server has (THREADS), so quick requests always get through."""

    def __init__(self, places: int, queue: int = 0, wait: float = 0):
        self._places = threading.BoundedSemaphore(places)
        self._inside = threading.BoundedSemaphore(places + queue)
        self._wait = wait

    @contextmanager
    def __call__(self) -> Iterator[None]:
        if not enabled():
            yield
            return
        busy = HTTPException(503, "The demo is busy right now. Please try again in a moment.", headers={"Retry-After": "10"})
        if not self._inside.acquire(blocking=False):
            raise busy
        try:
            if not self._places.acquire(timeout=self._wait):
                raise busy
            try:
                yield
            finally:
                self._places.release()
        finally:
            self._inside.release()


THREADS = 140
# An upload holds the whole PDF in memory and an export its audio, so only a few run at once. Pages and speech
# queue up by themselves at the OCR and Piper locks.
uploads, pages, speech, exports = Gate(3, 25, 45), Gate(40), Gate(30), Gate(2, 10, 60)

# kind -> (requests, seconds) per IP address. Generous for a person, tight for a script. One person can have
# many addresses, so the gates and caps above still matter.
RATES = {"upload": (20, 3600), "page": (600, 600), "speech": (900, 600), "export": (60, 3600)}
_MAX_TRACKED = 20_000
_hits: dict[tuple[str, str], deque[float]] = {}
_hits_lock = threading.Lock()


def client_ip(request: Request) -> str:
    """The visitor's address as Hugging Face's proxy saw it.

    The proxy adds it to the end of X-Forwarded-For (checked on a Space, December 2026). Whatever comes before
    it was sent by the visitor and can be made up. Behind a different chain of proxies, check this again.
    """
    last = ",".join(request.headers.getlist("x-forwarded-for")).split(",")[-1].strip()
    address = last or (request.client.host if request.client else "?")
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address[:64]
    if ip.version == 6:  # a home connection has a whole /64 to pick from
        return str(ipaddress.ip_network((ip, 64), strict=False))
    return str(ip)


def rate(kind: str, request: Request) -> None:
    if not enabled():
        return
    limit, window = RATES[kind]
    now = time.monotonic()
    with _hits_lock:
        if len(_hits) > _MAX_TRACKED:
            for k in [k for k, q in _hits.items() if not q or now - q[-1] > RATES[k[0]][1]]:
                del _hits[k]
            if len(_hits) > _MAX_TRACKED:  # a flood of addresses
                _hits.clear()
        q = _hits.setdefault((kind, client_ip(request)), deque())
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= limit:
            wait = int(window - (now - q[0])) + 1
            raise HTTPException(429, f"That is a lot of requests for a small demo. Please try again in {-(-wait // 60)} min.",
                                headers={"Retry-After": str(wait)})
        q.append(now)


class HostedMiddleware:
    """Refuse oversized request bodies before they reach the disk, and keep API answers out of shared caches."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not enabled() or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        is_upload = scope["path"].rstrip("/") == "/api/books"
        limit = (max_upload_mb() + 1) * MB if is_upload else MB  # 1 MB on top for the form around the file
        message = f"The PDF is larger than {max_upload_mb()} MB." if is_upload else "The request is too large."
        length = dict(scope["headers"]).get(b"content-length", b"0")
        if not length.isdigit() or int(length) > limit:
            await JSONResponse({"detail": message}, 413)(scope, receive, send)
            return
        got = 0

        async def counted():
            nonlocal got
            msg = await receive()
            got += len(msg.get("body", b""))
            if got > limit:  # sent without a length
                raise HTTPException(413, message)
            return msg

        async def private(msg):
            if msg["type"] == "http.response.start" and not any(k.lower() == b"cache-control" for k, _ in msg["headers"]):
                msg["headers"] = [*msg["headers"], (b"cache-control", b"private, no-store")]
            await send(msg)

        await self.app(scope, counted, private)
