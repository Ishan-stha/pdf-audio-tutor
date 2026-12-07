"""Books on disk, and a cache of parsed page scripts.

data/books/<id>/book.pdf       the uploaded PDF
data/books/<id>/meta.json      Book fields plus the document's body font size
data/books/<id>/pages/<n>.json the page script and the dialogue state at the end of the page

The functions take the folder that holds the books; without one they use data/books. A public demo
(hosted.py) has one such folder per visitor.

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
from weakref import WeakValueDictionary

import pymupdf

from .models import Book, PageScript
from .parse import Carry, document_body_size, parse_page
from .pdflock import PDF

DATA = Path(os.environ.get("PDF_AUDIO_DATA", Path(__file__).resolve().parents[1] / "data"))
BOOKS = DATA / "books"


class _PageLock:
    """Held while one page is read, so two requests for a scanned page do not both run OCR."""

    def __init__(self) -> None:
        self.lock = threading.Lock()


_page_locks: WeakValueDictionary[Path, _PageLock] = WeakValueDictionary()
_page_locks_guard = threading.Lock()


class NotFound(Exception):
    pass


class BadPdf(Exception):
    pass


def sample_dir() -> Path:
    """A shelf with only the sample lesson, its pages already read (made by warm.py)."""
    return DATA / "sample"


def _dir(book_id: str, books: Path | None = None) -> Path:
    if not book_id.isalnum():
        raise NotFound(book_id)
    d = (books or BOOKS) / book_id
    try:
        os.utime(d / "meta.json")  # when the book was last used, for hosted.sweep
    except OSError as e:
        raise NotFound(book_id) from e
    return d


def list_books(books: Path | None = None) -> list[Book]:
    root = books or BOOKS
    if not root.exists():
        return []
    found = []
    for d in root.iterdir():
        meta = d / "meta.json"
        if meta.exists():
            found.append(Book.model_validate_json(meta.read_text("utf-8")))
    return sorted(found, key=lambda b: b.created_at, reverse=True)


def get_book(book_id: str, books: Path | None = None) -> Book:
    return Book.model_validate_json((_dir(book_id, books) / "meta.json").read_text("utf-8"))


def pdf_path(book_id: str, books: Path | None = None) -> Path:
    return _dir(book_id, books) / "book.pdf"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _inspect(data: bytes, max_pages: int | None) -> tuple[int, str, float]:
    """(pages, title, body font size) of a PDF, or BadPdf."""
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as e:  # PyMuPDF raises several types for broken files
        raise BadPdf(f"Not a readable PDF: {e}") from e
    with doc:
        if doc.needs_pass:
            raise BadPdf("The PDF is password-protected.")
        if doc.page_count == 0:
            raise BadPdf("The PDF has no pages.")
        if max_pages and doc.page_count > max_pages:
            raise BadPdf(f"The PDF has {doc.page_count} pages; the limit is {max_pages}.")
        return doc.page_count, (doc.metadata or {}).get("title") or "", document_body_size(doc)


def add_book(data: bytes, filename: str, base_lang: str = "en", target_lang: str = "fr",
             books: Path | None = None, max_pages: int | None = None) -> Book:
    with PDF:
        pages, title, body = _inspect(data, max_pages)
    title = title or Path(filename).stem
    book = Book(
        id=uuid.uuid4().hex[:12], title=title.strip() or "Untitled", filename=filename, pages=pages,
        base_lang=base_lang, target_lang=target_lang, created_at=_now(),
    )
    d = (books or BOOKS) / book.id
    (d / "pages").mkdir(parents=True)
    (d / "book.pdf").write_bytes(data)
    meta = book.model_dump() | {"body_size": body}
    (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), "utf-8")
    return book


def copy_book(source: Path, books: Path) -> Book:
    """Put a copy of the book in folder `source` on another shelf, with the pages already read."""
    meta = json.loads((source / "meta.json").read_text("utf-8"))
    meta |= {"id": uuid.uuid4().hex[:12], "created_at": _now()}
    d = books / meta["id"]
    shutil.copytree(source, d, ignore=shutil.ignore_patterns("meta.json"))
    (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), "utf-8")
    return Book.model_validate(meta)


def delete_book(book_id: str, books: Path | None = None) -> None:
    shutil.rmtree(_dir(book_id, books))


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


def get_page(book_id: str, n: int, books: Path | None = None) -> PageScript:
    d = _dir(book_id, books)
    hit = _cached(d, n)
    if hit:
        return PageScript.model_validate(hit["script"])
    with _page_locks_guard:
        key = d / str(n)
        page_lock = _page_locks.get(key) or _PageLock()
        _page_locks[key] = page_lock
    with page_lock.lock:
        hit = _cached(d, n)  # another request may have read it while we waited
        return PageScript.model_validate(hit["script"]) if hit else _read_page(d, n)


def _read_page(d: Path, n: int) -> PageScript:
    meta = json.loads((d / "meta.json").read_text("utf-8"))
    if not 0 <= n < meta["pages"]:
        raise NotFound(f"page {n}")
    with PDF, pymupdf.open(d / "book.pdf") as doc:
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
