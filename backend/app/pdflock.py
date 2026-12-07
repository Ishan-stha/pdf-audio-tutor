"""One lock for all PyMuPDF work (it is not thread-safe), which OCR can step out of.

Reading a scanned page takes seconds, nearly all of it in the OCR models and none of it in PyMuPDF.
released() lets other pages be parsed meanwhile.
"""
from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager


class PdfLock:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._owner: int | None = None

    def __enter__(self) -> PdfLock:
        self._lock.acquire()
        self._owner = threading.get_ident()
        return self

    def __exit__(self, *exc: object) -> None:
        self._owner = None
        self._lock.release()

    @contextmanager
    def released(self) -> Iterator[None]:
        """Give the lock up for a while. Does nothing in a thread that does not hold it (scripts, tests)."""
        if self._owner != threading.get_ident():
            yield
            return
        self.__exit__()
        try:
            yield
        finally:
            self.__enter__()


PDF = PdfLock()
