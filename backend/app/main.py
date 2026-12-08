"""HTTP API for PDF Audio Tutor.

Run (from backend/):  uvicorn app.main:app --reload
"""
from __future__ import annotations

import atexit
import mimetypes
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import export, hosted, pronounce, store, tts
from .models import Book, PageScript

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "samples" / "sample-french-lesson.pdf"


@asynccontextmanager
async def lifespan(_: FastAPI):
    if hosted.enabled():
        hosted.start()
    yield
    hosted.stop()


app = FastAPI(title="PDF Audio Tutor", version="0.1.0", lifespan=lifespan)
app.add_middleware(hosted.HostedMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _404(e: Exception) -> HTTPException:
    return HTTPException(404, f"Not found: {e}")


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


@app.get("/api/config")
def config() -> dict:
    return hosted.config()


def _shelf(x_session: Annotated[str | None, Header()] = None) -> Path:
    """Where this request's books are: the one library of a local app, or the visitor's own on a public demo."""
    return hosted.shelf(x_session) if hosted.enabled() else store.BOOKS


Shelf = Annotated[Path, Depends(_shelf)]


@app.get("/api/books", response_model=list[Book])
def books(shelf: Shelf) -> list[Book]:
    return store.list_books(shelf)


@app.post("/api/books", response_model=Book, status_code=201)
def upload(request: Request, shelf: Shelf, file: UploadFile = File(...),
           base_lang: str = Form("en"), target_lang: str = Form("fr")) -> Book:
    hosted.rate("upload", request)
    with hosted.uploads():
        limit = hosted.max_upload_mb() * hosted.MB
        data = file.file.read(limit + 1)
        if len(data) > limit:
            raise HTTPException(413, f"The PDF is larger than {hosted.max_upload_mb()} MB.")
        if hosted.enabled():
            hosted.check_room(shelf, len(data), SAMPLE.name)
        try:
            return store.add_book(data, file.filename or "book.pdf", base_lang, target_lang, shelf,
                                  hosted.max_book_pages() if hosted.enabled() else None)
        except store.BadPdf as e:
            raise HTTPException(400, str(e)) from e


@app.post("/api/books/sample", response_model=Book, status_code=201)
def sample(request: Request, shelf: Shelf) -> Book:
    """Load the bundled, copyright-free sample lesson (once)."""
    for b in store.list_books(shelf):
        if b.filename == SAMPLE.name:
            return b
    hosted.rate("page", request)
    ready = next(store.sample_dir().glob("*/meta.json"), None) if hosted.enabled() else None
    if ready:
        return store.copy_book(ready.parent, shelf)
    if not SAMPLE.exists():
        sys.path.insert(0, str(SAMPLE.parent))
        from make_sample import build  # type: ignore[import-not-found]
        build(SAMPLE)
    return store.add_book(SAMPLE.read_bytes(), SAMPLE.name, books=shelf)


@app.get("/api/books/{book_id}", response_model=Book)
def book(book_id: str, shelf: Shelf) -> Book:
    try:
        return store.get_book(book_id, shelf)
    except store.NotFound as e:
        raise _404(e) from e


@app.delete("/api/books/{book_id}", status_code=204)
def delete(book_id: str, shelf: Shelf) -> Response:
    try:
        store.delete_book(book_id, shelf)
    except store.NotFound as e:
        raise _404(e) from e
    return Response(status_code=204)


@app.get("/api/books/{book_id}/file")
def pdf(book_id: str, shelf: Shelf) -> FileResponse:
    try:
        return FileResponse(store.pdf_path(book_id, shelf), media_type="application/pdf")
    except store.NotFound as e:
        raise _404(e) from e


@app.get("/api/books/{book_id}/pages/{n}", response_model=PageScript)
def page(book_id: str, n: int, request: Request, shelf: Shelf) -> PageScript:
    hosted.rate("page", request)
    try:
        with hosted.pages():
            return store.get_page(book_id, n, shelf)
    except store.NotFound as e:
        raise _404(e) from e


@app.get("/api/books/{book_id}/pages/{n}/pronunciation/{script}")
def pronunciation(book_id: str, n: int, script: str, request: Request, shelf: Shelf) -> dict[str, str]:
    """The page's pronunciation guides in another script ("ne": Nepali), by segment id. Guides that could not be
    matched to the French before them are left out."""
    if script not in pronounce.SCRIPTS:
        raise HTTPException(404, f"Unknown script: {script}")
    hosted.rate("page", request)
    try:
        with hosted.pages():
            return pronounce.page_guides(book_id, n, script, shelf)
    except store.NotFound as e:
        raise _404(e) from e
    except pronounce.Unavailable as e:
        raise HTTPException(503, str(e)) from e


# ---------------------------------------------------------------- neural voices (optional Piper)

atexit.register(tts.shutdown)


@app.get("/api/tts/voices")
def tts_voices() -> dict:
    """Whether Piper is available, and every offered voice with its install state."""
    return tts.voice_list(installed_only=hosted.enabled())


@app.post("/api/tts/voices/{voice_id}/install", status_code=202)
def tts_install(voice_id: str) -> dict:
    """Start downloading a voice; poll GET /api/tts/voices for progress."""
    if hosted.enabled():
        raise HTTPException(403, "The demo's voices are already installed.")
    if voice_id not in tts.VOICES:
        raise HTTPException(404, f"Unknown voice: {voice_id}")
    status = tts.engine_status()
    if not status["available"]:
        raise HTTPException(503, status["reason"])
    return tts.install(voice_id)


class SpeakRequest(BaseModel):
    voice: str = Field(max_length=100)
    text: str = Field(max_length=tts.MAX_TEXT * 4)


def _speak(voice: str, text: str) -> Response:
    try:
        s = tts.cached(voice, text)
        if s is None:
            with hosted.speech():
                s = tts.synthesize(voice, text)
    except KeyError as e:
        raise HTTPException(404, f"Unknown voice: {voice}") from e
    except tts.BadRequest as e:
        raise HTTPException(400, str(e)) from e
    except tts.Unavailable as e:
        raise HTTPException(503, str(e)) from e
    except tts.NotInstalled as e:
        raise HTTPException(409, str(e)) from e
    except tts.TtsError as e:
        raise HTTPException(502, f"Piper could not read this line: {e}") from e
    headers = {"X-TTS-Cache": "hit" if s.cached else "miss", "Cache-Control": "private, max-age=86400"}
    return Response(s.wav, media_type="audio/wav", headers=headers)


@app.get("/api/tts")
def tts_get(voice: str, text: str) -> Response:
    """WAV audio of `text` read by `voice`. Speed is applied by the browser."""
    if hosted.enabled():  # the text would end up in the server's access log
        raise HTTPException(405, "Use POST.")
    if len(text) > tts.MAX_TEXT * 4:
        raise HTTPException(400, "The text is too long.")
    return _speak(voice, text)


@app.post("/api/tts")
def tts_post(req: SpeakRequest, request: Request, _: Shelf) -> Response:
    hosted.rate("speech", request)
    return _speak(req.voice, req.text)


# ---------------------------------------------------------------- MP3 export

def _export_pages(book: Book, shelf: Path, pages: range, opts: export.ExportOptions) -> tuple[list[list[tuple[str, str]]], int]:
    out, skipped = [], 0
    for n in pages:
        lines, s = export.page_lines(store.get_page(book.id, n, shelf), book, opts)
        out.append([(v, piece) for v, text in lines for piece in export.split_long(text, tts.MAX_TEXT)])
        skipped += s
    return out, skipped


def _check_voices(pages: list[list[tuple[str, str]]]) -> None:
    status = tts.engine_status()
    if not status["available"]:
        raise HTTPException(503, status["reason"])
    missing = sorted({tts.VOICES[v].name for lines in pages for v, _ in lines if not tts.is_installed(tts.VOICES[v])})
    if missing:
        raise HTTPException(409, f"Install these voices first: {', '.join(missing)}.")


def _synthesize_all(lines: list[tuple[str, str]]) -> list[tts.Synth]:
    """Different voices run in parallel (one Piper process each); lines of one voice queue up."""
    if not lines:
        return []
    with ThreadPoolExecutor(max_workers=min(tts.MAX_WORKERS, len({v for v, _ in lines}))) as pool:
        try:
            return list(pool.map(lambda line: tts.synthesize(*line), lines))
        except tts.TtsError as e:
            raise HTTPException(502, f"Piper could not read a line: {e}") from e


def _book_and_range(book_id: str, shelf: Path, first: int, last: int) -> tuple[Book, range]:
    try:
        book = store.get_book(book_id, shelf)
    except store.NotFound as e:
        raise _404(e) from e
    try:
        return book, export.page_range(first, last, book.pages)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/books/{book_id}/export/prepare")
def export_prepare(book_id: str, opts: export.PrepareOptions, request: Request, shelf: Shelf) -> dict:
    """Synthesize one page of an export into the cache, so the client can show progress page by
    page; the export itself then only joins cached audio."""
    hosted.rate("export", request)
    book, _ = _book_and_range(book_id, shelf, opts.first_page, opts.last_page)
    if not opts.first_page <= opts.page <= opts.last_page:
        raise HTTPException(400, "The page is outside the export range.")
    t0 = time.perf_counter()
    with hosted.exports():
        pages, skipped = _export_pages(book, shelf, range(opts.page - 1, opts.page), opts)
        _check_voices(pages)
        done = _synthesize_all(pages[0])
    return {
        "page": opts.page,
        "lines": len(done),
        "cached": sum(s.cached for s in done),
        "skipped": skipped,
        "seconds": round(time.perf_counter() - t0, 2),
    }


@app.post("/api/books/{book_id}/export")
def export_mp3(book_id: str, opts: export.ExportOptions, request: Request, shelf: Shelf) -> Response:
    """One MP3 of the pages first_page..last_page (1-based, inclusive), read like the player would."""
    hosted.rate("export", request)
    with hosted.exports():
        return _export_mp3(book_id, opts, shelf)


def _export_mp3(book_id: str, opts: export.ExportOptions, shelf: Path) -> Response:
    book, pages_range = _book_and_range(book_id, shelf, opts.first_page, opts.last_page)
    pages, skipped = _export_pages(book, shelf, pages_range, opts)
    _check_voices(pages)
    if not any(pages):
        raise HTTPException(400, "Nothing to read on these pages in this reading mode.")
    t0 = time.perf_counter()
    flat = _synthesize_all([line for lines in pages for line in lines])
    wavs, i = [], 0
    for lines in pages:
        wavs.append([s.wav for s in flat[i:i + len(lines)]])
        i += len(lines)
    try:
        writer = export.Mp3Writer()
    except ImportError as e:
        raise HTTPException(503, "MP3 export needs lameenc: pip install -r requirements-tts.txt") from e
    mp3 = export.render(wavs, writer, tts.read_wav)
    title = re.sub(r"[^\w\- ]+", "", book.title).strip() or "book"
    name = f"{title} p{opts.first_page}-{opts.last_page}.mp3"
    ascii_name = name.encode("ascii", "ignore").decode() or "export.mp3"
    headers = {
        "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}",
        "X-Export-Seconds": f"{writer.seconds:.1f}",
        "X-Export-Skipped": str(skipped),
        "X-Export-Compute": f"{time.perf_counter() - t0:.2f}",
        "Access-Control-Expose-Headers": "Content-Disposition, X-Export-Seconds, X-Export-Skipped",
    }
    return Response(mp3, media_type="audio/mpeg", headers=headers)


# In production the built frontend is served from the same origin.
# Windows' registry can map .mjs to text/plain, and browsers refuse module scripts (the pdf.js worker) with that type.
mimetypes.add_type("text/javascript", ".mjs")
DIST = ROOT / "frontend" / "dist"
if DIST.exists():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="frontend")
