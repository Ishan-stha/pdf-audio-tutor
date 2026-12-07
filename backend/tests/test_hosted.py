"""Public demo mode: private libraries, limits, and cleaning up."""
from __future__ import annotations

import os
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app import hosted, ocr, store, tts
from app.main import app
from app.pdflock import PDF, PdfLock

A = {"X-Session": "a" * 43}
B = {"X-Session": "b" * 43}


@pytest.fixture()
def demo(tmp_path, monkeypatch):
    monkeypatch.setenv("PDF_AUDIO_HOSTED", "1")
    monkeypatch.setattr(store, "DATA", tmp_path)
    monkeypatch.setattr(store, "BOOKS", tmp_path / "books")
    monkeypatch.setattr(tts, "ROOT", tmp_path / "tts")
    hosted._hits.clear()
    yield TestClient(app)
    hosted._hits.clear()


def put(c, pdf, who=A, name="lesson.pdf"):
    return c.post("/api/books", files={"file": (name, pdf.read_bytes(), "application/pdf")}, headers=who)


def test_config_says_what_kind_of_server_this_is(demo, monkeypatch):
    cfg = demo.get("/api/config").json()
    assert cfg["hosted"] and cfg["max_upload_mb"] == 50 and cfg["keep_hours"] == 3
    monkeypatch.delenv("PDF_AUDIO_HOSTED")
    cfg = demo.get("/api/config").json()
    assert not cfg["hosted"] and cfg["max_upload_mb"] == 200


def test_only_a_public_demo_with_a_valid_id_has_analytics(demo, monkeypatch):
    def ga_id():
        return demo.get("/api/config").json()["ga_id"]

    monkeypatch.delenv("PDF_AUDIO_GA_ID", raising=False)
    assert ga_id() is None
    monkeypatch.setenv("PDF_AUDIO_GA_ID", " G-TEST123456 ")
    assert ga_id() == "G-TEST123456"
    monkeypatch.setenv("PDF_AUDIO_GA_ID", "UA-1234-5")
    assert ga_id() is None
    monkeypatch.setenv("PDF_AUDIO_GA_ID", "G-TEST123456")
    monkeypatch.delenv("PDF_AUDIO_HOSTED")
    assert ga_id() is None


def test_a_visitor_cannot_see_or_touch_another_visitors_book(demo, sample_pdf):
    book = put(demo, sample_pdf).json()
    url = f"/api/books/{book['id']}"
    assert [b["id"] for b in demo.get("/api/books", headers=A).json()] == [book["id"]]
    assert demo.get("/api/books", headers=B).json() == []
    export = {"first_page": 1, "last_page": 1}
    for who, status in ((B, 404), ({}, 401)):
        assert demo.get(url, headers=who).status_code == status
        assert demo.get(url + "/file", headers=who).status_code == status
        assert demo.get(url + "/pages/0", headers=who).status_code == status
        assert demo.delete(url, headers=who).status_code == status
        assert demo.post(url + "/export", json=export, headers=who).status_code == status
        assert demo.post(url + "/export/prepare", json={**export, "page": 1}, headers=who).status_code == status
    assert demo.get(url + "/file", headers=A).content[:4] == b"%PDF"
    assert demo.get(url + "/pages/0", headers=A).json()["segments"]
    assert demo.delete(url, headers=A).status_code == 204


def test_every_book_and_speech_route_needs_a_session(demo):
    for who in ({}, {"X-Session": "short"}, {"X-Session": "../" * 20}):
        assert demo.get("/api/books", headers=who).status_code == 401
        assert demo.post("/api/books/sample", headers=who).status_code == 401
        assert demo.post("/api/tts", json={"voice": "fr_FR-siwis-medium", "text": "Bonjour"}, headers=who).status_code == 401


def test_answers_are_not_kept_by_shared_caches(demo, sample_pdf):
    book = put(demo, sample_pdf).json()
    for url in ("/api/books", f"/api/books/{book['id']}/file"):
        assert demo.get(url, headers=A).headers["cache-control"] == "private, no-store"


def test_upload_limits(demo, sample_pdf, monkeypatch):
    monkeypatch.setenv("PDF_AUDIO_MAX_BOOK_PAGES", "2")
    r = put(demo, sample_pdf)
    assert r.status_code == 400 and "limit is 2" in r.json()["detail"]
    monkeypatch.delenv("PDF_AUDIO_MAX_BOOK_PAGES")

    monkeypatch.setenv("PDF_AUDIO_MAX_BOOKS", "1")
    assert put(demo, sample_pdf).status_code == 201
    assert put(demo, sample_pdf).status_code == 409
    assert demo.post("/api/books/sample", headers=A).status_code == 201  # the sample does not count
    assert put(demo, sample_pdf, B).status_code == 201

    monkeypatch.setenv("PDF_AUDIO_MAX_DISK_MB", "0.0001")
    assert put(demo, sample_pdf, {"X-Session": "c" * 43}).status_code == 503


def test_oversized_bodies_are_refused_early(demo, monkeypatch):
    monkeypatch.setenv("PDF_AUDIO_MAX_UPLOAD_MB", "1")
    big = b"x" * (2 * hosted.MB + 10)
    r = demo.post("/api/books", files={"file": ("x.pdf", big, "application/pdf")}, headers=A)
    assert r.status_code == 413 and "1 MB" in r.json()["detail"]

    def chunks():  # no Content-Length
        for i in range(0, len(big), 65536):
            yield big[i:i + 65536]

    r = demo.post("/api/books", content=chunks(), headers=A | {"Content-Type": "multipart/form-data; boundary=x"})
    assert r.status_code in (400, 413)
    assert demo.post("/api/tts", content=big, headers=A | {"Content-Type": "application/json"}).status_code == 413


def test_rate_limit_is_per_address(demo, monkeypatch):
    monkeypatch.setitem(hosted.RATES, "page", (2, 60))
    url = "/api/books/nope/pages/0"
    one, two = A | {"X-Forwarded-For": "1.1.1.1"}, A | {"X-Forwarded-For": "2.2.2.2"}
    assert [demo.get(url, headers=one).status_code for _ in range(3)] == [404, 404, 429]
    assert demo.get(url, headers=two).status_code == 404


def test_a_made_up_address_gives_no_new_allowance(demo, monkeypatch):
    monkeypatch.setitem(hosted.RATES, "page", (2, 60))

    def get(forwarded):  # what the visitor sent, then the real address, added by the proxy
        headers = [*A.items(), *(("X-Forwarded-For", f) for f in forwarded)]
        return demo.get("/api/books/nope/pages/0", headers=headers).status_code

    assert [get(["203.0.113.1, 1.1.1.1"]), get(["203.0.113.2, 1.1.1.1"])] == [404, 404]
    assert get(["203.0.113.3, 1.1.1.1"]) == 429
    assert get(["203.0.113.3, 198.51.100.9, 1.1.1.1"]) == 429
    assert get(["203.0.113.4", "1.1.1.1"]) == 429  # as two headers
    assert get(["1.1.1.1"]) == 429
    assert get(["1.1.1.1, 2.2.2.2"]) == 404  # pretending to be a blocked visitor does not block you


@pytest.mark.parametrize(("forwarded", "expected"), [
    (None, "testclient"),
    ("", "testclient"),
    ("1.1.1.1", "1.1.1.1"),
    ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
    ("2001:db8:1:2:bbbb::2", "2001:db8:1:2::/64"),
    ("x" * 500, "x" * 64),
])
def test_client_address(forwarded, expected):
    from starlette.requests import Request
    headers = [] if forwarded is None else [(b"x-forwarded-for", forwarded.encode())]
    request = Request({"type": "http", "headers": headers, "client": ("testclient", 1)})
    assert hosted.client_ip(request) == expected


def test_a_gate_lets_a_few_wait_their_turn(demo):
    gate = hosted.Gate(1, queue=1, wait=20)
    inside, leave, order = threading.Event(), threading.Event(), []

    def first():
        with gate():
            inside.set()
            leave.wait(20)
            order.append("first")

    def second():
        with gate():
            order.append("second")

    a, b = threading.Thread(target=first), threading.Thread(target=second)
    a.start()
    assert inside.wait(20)
    b.start()
    leave.set()
    a.join(20)
    b.join(20)
    assert order == ["first", "second"]


def test_a_full_gate_says_busy_and_frees_its_place(demo):
    gate = hosted.Gate(1)
    with gate():
        with pytest.raises(Exception) as e, gate():
            pass
        assert e.value.status_code == 503
    with gate():
        pass


def test_voices_cannot_be_installed_by_visitors(demo):
    assert demo.post("/api/tts/voices/fr_FR-siwis-medium/install").status_code == 403
    assert demo.get("/api/tts", params={"voice": "fr_FR-siwis-medium", "text": "Bonjour"}).status_code == 405


def test_unused_books_and_audio_are_deleted(demo, sample_pdf):
    old, used = put(demo, sample_pdf).json()["id"], put(demo, sample_pdf, B).json()["id"]
    cache = tts.audio_cache()
    cache.put("ab" * 32, b"old")
    cache.put("cd" * 32, b"new")
    past = time.time() - 4 * 3600
    for meta in hosted.sessions_dir().glob("*/books/*/meta.json"):
        os.utime(meta, (past, past))
    os.utime(cache._path("ab" * 32), (past, past))
    assert demo.get(f"/api/books/{used}", headers=B).status_code == 200  # using it keeps it

    assert hosted.sweep() == 1
    assert demo.get(f"/api/books/{old}", headers=A).status_code == 404
    assert demo.get(f"/api/books/{used}", headers=B).status_code == 200
    assert cache.get("ab" * 32) is None and cache.get("cd" * 32) == b"new"


def test_the_prepared_sample_is_copied_for_each_visitor(demo, sample_pdf, monkeypatch):
    from app.main import SAMPLE
    ready = store.add_book(sample_pdf.read_bytes(), SAMPLE.name, books=store.sample_dir())
    store.get_page(ready.id, 0, store.sample_dir())
    a = demo.post("/api/books/sample", headers=A).json()
    b = demo.post("/api/books/sample", headers=B).json()
    assert len({a["id"], b["id"], ready.id}) == 3
    assert demo.post("/api/books/sample", headers=A).json()["id"] == a["id"]
    monkeypatch.setattr(store, "parse_page", None)  # its pages are already read
    assert demo.get(f"/api/books/{a['id']}/pages/0", headers=A).json()["segments"]
    assert demo.delete(f"/api/books/{a['id']}", headers=A).status_code == 204
    assert demo.get(f"/api/books/{b['id']}", headers=B).status_code == 200


def test_pinned_audio_survives_the_sweep(demo):
    tts.audio_cache().put("ef" * 32, b"sample")
    tts.pin_cache()
    hosted.sweep(time.time() + 1e6)
    assert tts._find_audio("ef" * 32) == b"sample"


def test_other_pages_are_parsed_while_ocr_runs(tmp_store, sample_pdf, monkeypatch):
    started, finish = threading.Event(), threading.Event()
    reads = []

    class SlowEngine:
        name = "slow"

        def read(self, image, area):
            reads.append(1)
            started.set()
            assert finish.wait(30)
            return []

    monkeypatch.setattr(ocr, "engine", lambda: SlowEngine())
    book = store.add_book(sample_pdf.read_bytes(), "x.pdf")
    store.get_page(book.id, 1)
    threads = [threading.Thread(target=store.get_page, args=(book.id, 2)) for _ in range(2)]
    for t in threads:
        t.start()
    try:
        assert started.wait(30)
        done = []
        quick = threading.Thread(target=lambda: done.append(store.get_page(book.id, 0)))
        quick.start()
        quick.join(20)
        assert done and done[0].segments
    finally:
        finish.set()
        for t in threads:
            t.join(30)
    assert len(reads) == 1  # two requests for the scanned page, one OCR run


def test_released_only_gives_up_a_lock_this_thread_holds():
    lock = PdfLock()
    with lock.released():
        pass
    with lock:
        with lock.released():
            assert lock._lock.acquire(blocking=False)
            lock._lock.release()
        assert not lock._lock.acquire(blocking=False)
    assert PDF._owner is None


def test_huge_pages_are_rendered_coarser():
    import pymupdf
    assert ocr._dpi(pymupdf.Rect(0, 0, 595, 842)) == ocr.DPI
    side = 14400
    dpi = ocr._dpi(pymupdf.Rect(0, 0, side, side))
    assert (side / 72 * dpi) ** 2 <= ocr.MAX_PIXELS
