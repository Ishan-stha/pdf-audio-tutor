from __future__ import annotations

import pytest

from app import lang
from app.names import guess_gender
from app.parse import Carry, document_body_size, parse_page


@pytest.fixture(scope="module")
def pages(sample_doc):
    body = document_body_size(sample_doc)
    out, carry = [], Carry()
    for i in range(sample_doc.page_count):
        script, carry = parse_page(sample_doc, i, carry, body_size=body, ocr=False)
        out.append(script)
    return out


def find(script, text):
    hits = [s for s in script.segments if s.text == text]
    assert hits, f"no segment {text!r} in {[s.text for s in script.segments]}"
    return hits[0]


# --- every line gets a language -------------------------------------------------

def test_french_phrases_are_french(pages):
    for t in ["Bonjour !", "Bonsoir !", "Je m’appelle Sophie.", "Comment allez-vous ?", "Ça va ?", "À bientôt !"]:
        seg = find(pages[0], t)
        assert (seg.lang, seg.kind) == ("fr", "text"), t


def test_english_explanations_and_translations_are_english(pages):
    for t in ["Hello!", "My name is Sophie.", "Very well, thank you.", "When you leave, say"]:
        assert find(pages[0], t).lang == "en", t


def test_english_note_in_brackets_is_not_a_pronunciation_guide(pages):
    seg = find(pages[0], "How are you? formal")
    assert (seg.kind, seg.lang) == ("text", "en")


def test_every_spoken_segment_has_highlight_boxes(pages):
    for p in pages:
        for s in p.segments:
            assert s.rects, s.text
            for x0, y0, x1, y1 in s.rects:
                assert 0 <= x0 < x1 <= p.width and 0 <= y0 < y1 <= p.height


# --- pronunciation guides --------------------------------------------------------

def test_pronunciation_guides_are_marked(pages):
    for t in ["bohN-zhoohr!", "sah vah?", "ey vooh?"]:
        assert find(pages[0], t).kind == "phonetic", t


@pytest.mark.parametrize("text,expected", [
    ("bohN-zhoohr", True), ("koh-mahN-tah-ley-vooh?", True), ("mehr-see boh-kooh, mah-dahm.", True),
    ("n’est-ce pas", False), ("Comment t’appelles-tu ?", False), ("It is a well-known fact.", False),
])
def test_phonetic_score(text, expected):
    assert (lang.phonetic_score(text) >= 0.3) is expected


# --- headings ---------------------------------------------------------------------

def test_headings(pages):
    assert find(pages[0], "Chapter 1: Saying Hello").kind == "heading"
    assert find(pages[0], "Saying goodbye").kind == "heading"
    # Normal-size text on a page that is mostly small print must not become a heading.
    seg = find(pages[1], "le voisin")
    assert (seg.kind, seg.lang) == ("text", "fr")


# --- dialogue -----------------------------------------------------------------------

def test_speakers_and_genders(pages):
    speakers = {s.name: s.gender for s in pages[1].speakers}
    assert speakers == {"Sophie": "f", "Thomas": "m", "Madame Durand": "f"}


def test_dialogue_lines_belong_to_their_speaker(pages):
    assert find(pages[1], "Moi, c’est Thomas.").speaker == "Thomas"
    assert find(pages[1], "Welcome to the building, miss!").speaker == "Madame Durand"
    labels = [s for s in pages[1].segments if s.kind == "speaker"]
    assert [s.text for s in labels] == ["Sophie", "Thomas", "Madame Durand", "Sophie"]


def test_narration_after_dialogue_has_no_speaker(pages):
    assert find(pages[1], "Words to know").speaker is None


# --- scanned pages -------------------------------------------------------------------

def test_scanned_page_needs_ocr_when_ocr_is_off(pages):
    assert pages[2].needs_ocr and pages[2].source == "none" and pages[2].segments == []


# --- gender rules ---------------------------------------------------------------------

@pytest.mark.parametrize("name,context,said,expected", [
    ("Christine", "Marc Sauval and his wife Christine are meeting Claire.", None, "f"),
    ("Rivet", "Madame Rivet arrives.", None, "f"),
    ("Monsieur Blanc", "", None, "m"),
    ("Dominique", "", ["Enchantée !"], "f"),
    ("Dominique", "", ["Je suis désolé."], "m"),
    ("Zorglub", "", None, None),
])
def test_guess_gender(name, context, said, expected):
    assert guess_gender(name, context, said)[0] == expected
