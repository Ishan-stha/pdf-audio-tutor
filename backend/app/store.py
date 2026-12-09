"""Books on disk, and a cache of parsed page scripts.

data/books/<id>/book.pdf       the uploaded PDF
data/books/<id>/meta.json      Book fields plus the document's body font size
data/books/<id>/pages/<n>.json the page script, the dialogue state at the end of the page and the parser's version

The functions take the folder that holds the books; without one they use data/books. A public demo
(hosted.py) has one such folder per visitor.

Nothing here is committed: data/ is in .gitignore.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
import uuid
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
from weakref import WeakValueDictionary

import pymupdf

from .models import Book, PageScript
from .parse import PARSER_VERSION, Carry, document_body_size, parse_page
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


def load_json(file: Path) -> dict | None:
    try:
        return json.loads(file.read_text("utf-8"))
    except (OSError, ValueError):  # not there, or being replaced (Windows)
        return None


def save_json(file: Path, data: dict) -> None:
    """Replace the file in one step: others may be reading it. If that fails, it is made again next time."""
    tmp = file.with_name(f"{file.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        for wait in (0.01, 0.05, 0.2, None):
            try:
                os.replace(tmp, file)
                return
            except PermissionError:  # Windows, while someone reads the old file
                if wait is None:
                    raise
                time.sleep(wait)
    except OSError:  # also when the book was deleted meanwhile
        with suppress(OSError):
            tmp.unlink()


def _saved(d: Path, n: int) -> dict | None:
    return load_json(d / "pages" / f"{n}.json")


def _cached(d: Path, n: int) -> dict | None:
    hit = _saved(d, n)
    if hit is None or hit.get("parser") != PARSER_VERSION:  # the segments of an older parser may differ
        return None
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


def _parse(doc: pymupdf.Document, d: Path, n: int, carry: Carry, args: dict) -> dict:
    """Read a page from the PDF, in the form it is saved in."""
    script, end = parse_page(doc, n, carry, **args)
    out = {"parser": PARSER_VERSION, "script": script.model_dump(),
           "carry": {"speaker": end.speaker, "genders": end.genders, "label_size": end.label_size}}
    if script.needs_ocr:
        out["ocr"] = _ocr_engine()
    # A page of an older parser can hold text from a scan or a picture. While no OCR engine is available, keep that.
    old = _saved(d, n)
    if old and old.get("parser") != PARSER_VERSION and _text_length(old) > _text_length(out) and _ocr_engine() is None:
        return old
    return out


def _text_length(page: dict) -> int:
    return sum(c.isalnum() for s in page["script"]["segments"] for c in s["text"])


def _read_page(d: Path, n: int) -> PageScript:
    meta = json.loads((d / "meta.json").read_text("utf-8"))
    if not 0 <= n < meta["pages"]:
        raise NotFound(f"page {n}")
    with PDF, pymupdf.open(d / "book.pdf") as doc:
        args = dict(base=meta["base_lang"], target=meta["target_lang"], body_size=meta.get("body_size"))
        # A dialogue can run over a page break, so start from where the previous page left off.
        carry = Carry()
        if n > 0:
            prev = _cached(d, n - 1) or _parse(doc, d, n - 1, Carry(), args)
            carry = Carry(prev["carry"]["speaker"], prev["carry"]["genders"], prev["carry"].get("label_size"))
        out = _parse(doc, d, n, carry, args)
    if out.get("parser") == PARSER_VERSION:
        save_json(d / "pages" / f"{n}.json", out)
    return PageScript.model_validate(out["script"])
