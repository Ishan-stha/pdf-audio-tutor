"""HTTP API for PDF Audio Tutor.

Run (from backend/):  uvicorn app.main:app --reload
"""
from __future__ import annotations

import sys
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from . import store
from .models import Book, PageScript

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "samples" / "sample-french-lesson.pdf"
MAX_UPLOAD = 200 * 1024 * 1024

app = FastAPI(title="PDF Audio Tutor", version="0.1.0")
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


@app.get("/api/books", response_model=list[Book])
def books() -> list[Book]:
    return store.list_books()


@app.post("/api/books", response_model=Book, status_code=201)
async def upload(file: UploadFile = File(...), base_lang: str = Form("en"), target_lang: str = Form("fr")) -> Book:
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "The PDF is larger than 200 MB.")
    try:
        return store.add_book(data, file.filename or "book.pdf", base_lang, target_lang)
    except store.BadPdf as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/books/sample", response_model=Book, status_code=201)
def sample() -> Book:
    """Load the bundled, copyright-free sample lesson (once)."""
    for b in store.list_books():
        if b.filename == SAMPLE.name:
            return b
    if not SAMPLE.exists():
        sys.path.insert(0, str(SAMPLE.parent))
        from make_sample import build  # type: ignore[import-not-found]
        build(SAMPLE)
    return store.add_book(SAMPLE.read_bytes(), SAMPLE.name)


@app.get("/api/books/{book_id}", response_model=Book)
def book(book_id: str) -> Book:
    try:
        return store.get_book(book_id)
    except store.NotFound as e:
        raise _404(e) from e


@app.delete("/api/books/{book_id}", status_code=204)
def delete(book_id: str) -> Response:
    try:
        store.delete_book(book_id)
    except store.NotFound as e:
        raise _404(e) from e
    return Response(status_code=204)


@app.get("/api/books/{book_id}/file")
def pdf(book_id: str) -> FileResponse:
    try:
        return FileResponse(store.pdf_path(book_id), media_type="application/pdf")
    except store.NotFound as e:
        raise _404(e) from e


@app.get("/api/books/{book_id}/pages/{n}", response_model=PageScript)
def page(book_id: str, n: int) -> PageScript:
    try:
        return store.get_page(book_id, n)
    except store.NotFound as e:
        raise _404(e) from e


# In production the built frontend is served from the same origin.
DIST = ROOT / "frontend" / "dist"
if DIST.exists():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="frontend")
