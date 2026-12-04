"""OCR on the sample's scanned page (page 3 is page 2 drawn as a picture, with no text layer).

Slow on first run: docTR downloads its models. Skipped when docTR is not installed.
"""
from __future__ import annotations

import pytest

pytest.importorskip("doctr")

from app.parse import Carry, document_body_size, parse_page  # noqa: E402


@pytest.fixture(scope="module")
def scanned(sample_doc):
    body = document_body_size(sample_doc)
    carry = parse_page(sample_doc, 1, body_size=body, ocr=False)[1]
    return parse_page(sample_doc, 2, Carry(), body_size=body)[0], carry


def test_scanned_page_is_read_with_ocr(scanned):
    script, _ = scanned
    assert script.source == "ocr" and not script.needs_ocr
    assert len([s for s in script.segments if s.kind == "text"]) >= 15


def test_ocr_page_finds_the_dialogue(scanned):
    script, _ = scanned
    names = {s.name for s in script.speakers}
    assert {"Sophie", "Thomas"} <= names


def test_ocr_page_has_french_and_english(scanned):
    script, _ = scanned
    langs = {s.lang for s in script.segments if s.kind == "text"}
    assert langs == {"en", "fr"}
    french = " ".join(s.text for s in script.segments if s.lang == "fr")
    assert "Bonjour" in french and "Merci" in french


def test_ocr_highlight_boxes_are_on_the_page(scanned):
    script, _ = scanned
    for s in script.segments:
        assert s.rects
        for x0, y0, x1, y1 in s.rects:
            assert 0 <= x0 < x1 <= script.width + 1 and 0 <= y0 < y1 <= script.height + 1
