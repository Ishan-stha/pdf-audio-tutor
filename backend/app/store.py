"""Books on disk, and a cache of parsed page scripts.

data/books/<id>/book.pdf       the uploaded PDF
data/books/<id>/meta.json      Book fields plus the document's body font size
data/books/<id>/pages/<n>.json the page script and the dialogue state at the end of the page

Nothing here is committed: data/ is in .gitignore.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pymupdf

from .models import Book, PageScript
from .parse import Carry, document_body_size, parse_page

DATA = Path(os.environ.get("PDF_AUDIO_DATA", Path(__file__).resolve().parents[1] / "data"))
BOOKS = DATA / "books"
_lock = threading.Lock()  # PyMuPDF is not thread-safe; parse one page at a time


class NotFound(Exception):
    pass


class BadPdf(Exception):
    pass


def _dir(book_id: str) -> Path:
    if not book_id.isalnum():
        raise NotFound(book_id)
    d = BOOKS / book_id
    if not (d / "meta.json").exists():
        raise NotFound(book_id)
    return d


def list_books() -> list[Book]:
    if not BOOKS.exists():
        return []
    books = []
    for d in BOOKS.iterdir():
        meta = d / "meta.json"
        if meta.exists():
            books.append(Book.model_validate_json(meta.read_text("utf-8")))
    return sorted(books, key=lambda b: b.created_at, reverse=True)


def get_book(book_id: str) -> Book:
    return Book.model_validate_json((_dir(book_id) / "meta.json").read_text("utf-8"))


def pdf_path(book_id: str) -> Path:
    return _dir(book_id) / "book.pdf"


def add_book(data: bytes, filename: str, base_lang: str = "en", target_lang: str = "fr") -> Book:
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as e:  # PyMuPDF raises several types for broken files
        raise BadPdf(f"Not a readable PDF: {e}") from e
    if doc.page_count == 0:
        raise BadPdf("The PDF has no pages.")
    if doc.needs_pass:
        raise BadPdf("The PDF is password-protected.")
    with _lock:
        body = document_body_size(doc)
    title = (doc.metadata or {}).get("title") or Path(filename).stem
    book = Book(
        id=uuid.uuid4().hex[:12], title=title.strip() or "Untitled", filename=filename, pages=doc.page_count,
        base_lang=base_lang, target_lang=target_lang, created_at=datetime.now(timezone.utc).isoformat(),
    )
    d = BOOKS / book.id
    (d / "pages").mkdir(parents=True)
    (d / "book.pdf").write_bytes(data)
    meta = book.model_dump() | {"body_size": body}
    (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), "utf-8")
    return book


def delete_book(book_id: str) -> None:
    shutil.rmtree(_dir(book_id))


def _ocr_engine() -> str | None:
    from . import ocr

    eng = ocr.engine()
    return eng.name if eng else None


def _cached(d: Path, n: int) -> dict | None:
    f = d / "pages" / f"{n}.json"
    if not f.exists():
        return None
    hit = json.loads(f.read_text("utf-8"))
    # A scanned page saved while no OCR engine was available is read again once one is,
    # instead of staying "scanned, no text" for good.
    if hit["script"].get("needs_ocr") and hit.get("ocr") is None and _ocr_engine() is not None:
        return None
    return hit


def get_page(book_id: str, n: int) -> PageScript:
    d = _dir(book_id)
    hit = _cached(d, n)
    if hit:
        return PageScript.model_validate(hit["script"])
    meta = json.loads((d / "meta.json").read_text("utf-8"))
    if not 0 <= n < meta["pages"]:
        raise NotFound(f"page {n}")
    with _lock:
        doc = pymupdf.open(d / "book.pdf")
        args = dict(base=meta["base_lang"], target=meta["target_lang"], body_size=meta.get("body_size"))
        # A dialogue can run over a page break, so start from where the previous page left off.
        prev = _cached(d, n - 1) if n > 0 else None
        if prev:
            carry = Carry(prev["carry"]["speaker"], prev["carry"]["genders"])
        elif n > 0:
            carry = parse_page(doc, n - 1, **args)[1]
        else:
            carry = Carry()
        script, end = parse_page(doc, n, carry, **args)
    out = {"script": script.model_dump(), "carry": {"speaker": end.speaker, "genders": end.genders}}
    if script.needs_ocr:
        out["ocr"] = _ocr_engine()
    (d / "pages" / f"{n}.json").write_text(json.dumps(out, ensure_ascii=False), "utf-8")
    return script
