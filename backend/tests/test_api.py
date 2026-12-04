from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_upload_read_and_delete(tmp_store, sample_pdf):
    c = TestClient(app)
    r = c.post("/api/books", files={"file": ("lesson.pdf", sample_pdf.read_bytes(), "application/pdf")})
    assert r.status_code == 201, r.text
    book = r.json()
    assert book["pages"] == 3 and book["target_lang"] == "fr"

    assert [b["id"] for b in c.get("/api/books").json()] == [book["id"]]
    assert c.get(f"/api/books/{book['id']}/file").content[:4] == b"%PDF"

    page = c.get(f"/api/books/{book['id']}/pages/1").json()
    assert {s["name"] for s in page["speakers"]} == {"Sophie", "Thomas", "Madame Durand"}
    # Second request comes from the cache and is identical.
    assert c.get(f"/api/books/{book['id']}/pages/1").json() == page

    assert c.get(f"/api/books/{book['id']}/pages/99").status_code == 404
    assert c.delete(f"/api/books/{book['id']}").status_code == 204
    assert c.get(f"/api/books/{book['id']}").status_code == 404


def test_rejects_non_pdf(tmp_store):
    r = TestClient(app).post("/api/books", files={"file": ("x.pdf", b"hello", "application/pdf")})
    assert r.status_code == 400


def test_bad_ids_are_404(tmp_store):
    c = TestClient(app)
    assert c.get("/api/books/..%2F..%2Fetc").status_code == 404
    assert c.get("/api/books/nope/pages/0").status_code == 404
