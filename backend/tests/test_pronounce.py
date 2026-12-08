"""Pronunciation guides in Nepali. Only the last tests need Piper; they skip themselves without it (as in CI)."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import pronounce
from app.main import app
from app.models import Segment
from app.nepali import to_nepali

# Checked by a fluent Nepali reader. Change a spelling here only after such a check.
REVIEWED = [
    ("tu", "ty", "त्यु"),
    ("rue", "ʁy", "र्\u200dयु"),
    ("une", "yn", "युन"),
    ("deux", "dø", "दु"),
    ("bleu", "blø", "ब्लु"),
    ("monsieur", "məsjø", "मस्यु"),
    ("heure", "œʁ", "अर"),
    ("sœur", "sœʁ", "सर"),
    ("petit", "pəti", "पति"),
    ("je", "ʒə", "झ"),
    ("jour", "ʒuʁ", "झुर"),
    ("rouge", "ʁuʒ", "रुझ"),
    ("rose", "ʁɔz", "रोज"),
    ("vin", "vɛ̃", "भँ"),
    ("vous", "vu", "भु"),
    ("voiture", "vwatyʁ", "भ्वात्युर"),
    ("un", "œ̃", "अँ"),
    ("pain", "pɛ̃", "पँ"),
    ("bon", "bɔ̃", "बोँ"),
    ("maison", "mɛzɔ̃", "मेजोँ"),
    ("blanc", "blɑ̃", "ब्लाँ"),
    ("enfant", "ɑ̃fɑ̃", "आँफाँ"),
    ("oui", "wi", "उइ"),
    ("moi", "mwa", "म्वा"),
    ("trois", "tʁwa", "त्र्वा"),
    ("huit", "yit", "युइत"),
    ("nuit", "nyi", "न्युइ"),
    ("cuisine", "kyizin", "क्युइजिन"),
    ("fille", "fij", "फिय्"),
    ("travail", "tʁavaj", "त्राभाय्"),
    ("soleil", "solɛj", "सोलेय्"),
    ("montagne", "mɔ̃taɲ", "मोँतान्य"),
    ("merci", "mɛʁsi", "मेर्सि"),
    ("bonjour", "bɔ̃ʒuʁ", "बोँझुर"),
    ("salut", "saly", "साल्यु"),
    ("beaucoup", "boku", "बोकु"),
    ("eau", "o", "ओ"),
    ("fromage", "fʁomaʒ", "फ्रोमाझ"),
    ("français", "fʁɑ̃sɛ", "फ्राँसे"),
    ("quatre", "katʁ", "कात्र"),
    ("Au revoir", "o ʁəvwaʁ", "ओ रभ्वार"),
    ("Enchanté", "ɑ̃ʃɑ̃te", "आँशाँते"),
    ("S'il vous plaît", "sil vu plɛ", "सिल भु प्ले"),
    ("Comment allez-vous ?", "kɔmɑ̃ talevu", "कोमाँ तालेभु"),
    ("Je m'appelle Marc", "ʒə mapɛl maʁk", "झ मापेल मार्क"),
    ("Les enfants", "le zɑ̃fɑ̃", "ले जाँफाँ"),
    ("Vous avez", "vu zave", "भु जाभे"),
    ("C'est un ami", "sɛ tœ̃ nami", "से तँ नामि"),
    ("Je ne sais pas", "ʒə nə sɛ pa", "झ न से पा"),
    ("Où est la gare ?", "u ɛ la ɡaʁ", "उ ए ला गार"),
]


@pytest.mark.parametrize(("french", "ipa", "nepali"), REVIEWED, ids=[r[0] for r in REVIEWED])
def test_reviewed_spellings(french, ipa, nepali):
    assert to_nepali(ipa) == nepali


def test_punctuation_and_unknown_sounds():
    assert to_nepali("mɛʁsi boku, madam. a bjɛ̃to!") == "मेर्सि बोकु, मादाम। आ ब्यँतो!"
    assert to_nepali("ləta,") == "लता"
    assert to_nepali("ʘa") is None
    assert to_nepali("") is None


# ---------------------------------------------------------------- matching the printed guide

@pytest.mark.parametrize(("ipa", "guide", "expected"), [
    ("bɔ̃ʒuʁ!", "bohN-zhoohr!", "bɔ̃ʒuʁ!"),
    ("bɔ̃ʒuʁ, sava, mɛʁsi", "mehr-see", "mɛʁsi"),  # only the last word belongs to the guide
    ("yit", "weet", "yit"),
    ("bɔ̃ʒuʁ", "ruh-vwahr", None),
    ("", "mehr-see", None),
    ("bɔ̃ʒuʁ", "...", None),
    # linking follows the guide
    ("vuz ave", "vooh zah-vey", "vu zave"),  # moved to the next word
    ("ʒabit o", "zhah-beet oh", "ʒabit o"),  # stays
    ("yn asjɛt", "ewn ah-syeht", "yn asjɛt"),
    ("kɔmɑ̃ alevu?", "koh-mahN tah-ley-vooh?", "kɔmɑ̃ talevu?"),  # missing from the IPA
    ("bjɛ̃n oʒuʁdyi", "byaN oh-zhoohr-dwee", "bjɛ̃ oʒuʁdyi"),  # not linked in the guide
])
def test_fit(ipa, guide, expected):
    nfd = pronounce.clean_ipa
    assert pronounce.fit(nfd(ipa), guide) == (expected and nfd(expected))


def seg(text, kind="text", lang="fr", speaker=None):
    return Segment(id=text, text=text, lang=lang, kind=kind, style="regular", speaker=speaker, block=0)


def test_french_before():
    before = lambda *segs: pronounce.french_before(list(segs), len(segs) - 1, "fr")  # noqa: E731
    guide = seg("guide", "phonetic")
    assert before(seg("Say", lang="en"), seg("Merci."), guide) == "Merci."
    assert before(seg("l’hôtel"), seg("m", lang="en"), guide) == "l’hôtel,"
    assert before(seg("têtu"), seg("e", lang="en"), guide) == "têtu,"
    assert before(seg("Merci"), seg("e"), guide) == "Merci, e,"  # the letter itself, not a mark
    assert before(seg("Merci"), seg("thank you", lang="en"), guide) == ""
    assert before(seg("Salut"), seg("sah-lew", "phonetic"), seg("Merci"), guide) == "Merci,"
    marc = seg("guide", "phonetic", speaker="Marc")
    assert before(seg("Oui.", speaker="Anne"), seg("Merci.", speaker="Marc"), seg("Salut !", speaker="Marc"), marc) == "Merci. Salut !"
    assert before(guide) == ""


def test_text_is_prepared_for_espeak():
    assert pronounce.speakable("Allons-y !") == "Allons-i !"
    assert pronounce.speakable("Il est 11h15 [onze heures quinze].") == "Il est onze heures quinze."
    assert pronounce.speakable("Il y a deux [2] pays") == "Il y a deux [2] pays"
    assert pronounce.clean_ipa("kˌatʁvˈɛ̃; lə- ʃˈa") == pronounce.clean_ipa("katʁəvɛ̃, lə ʃa")


# ---------------------------------------------------------------- API

@pytest.fixture()
def book(tmp_store, sample_pdf):
    return tmp_store.add_book(sample_pdf.read_bytes(), "sample.pdf")


def url(book, page=0, script="ne"):
    return f"/api/books/{book.id}/pages/{page}/pronunciation/{script}"


def test_api(book, tmp_store, monkeypatch):
    calls = []

    def fake(texts):
        calls.append(texts)
        return [pronounce.clean_ipa("bɔ̃ʒˈuʁ!") if "Bonjour" in t else "" for t in texts]

    monkeypatch.setattr(pronounce, "french_ipa", fake)
    client = TestClient(app)
    got = client.get(url(book)).json()
    texts = {s.id: s.text for s in tmp_store.get_page(book.id, 0).segments}
    assert {texts[k]: v for k, v in got.items()} == {"bohN-zhoohr!": "बोँझुर!"}
    assert client.get(url(book)).json() == got and len(calls) == 1  # saved
    assert len(tmp_store.get_page(book.id, 0).segments) == len(texts)  # the saved IPA is not taken for a page
    monkeypatch.setattr(pronounce, "VERSION", pronounce.VERSION + 1)
    client.get(url(book))
    assert len(calls) == 2  # an older version is made again


def test_ipa_of_an_older_parser_is_not_used(book, tmp_store, monkeypatch):
    """The IPA is saved by segment id, and the older parser may have given that id to another guide."""
    monkeypatch.setattr(pronounce, "french_ipa", lambda texts: [pronounce.clean_ipa("bɔ̃ʒuʁ!") if "Bonjour" in t else "" for t in texts])
    client = TestClient(app)
    got = client.get(url(book)).json()
    guides = [s.id for s in tmp_store.get_page(book.id, 0).segments if s.kind == "phonetic"]
    file = tmp_store.BOOKS / book.id / "pages" / "0.ipa.json"
    version = json.loads(file.read_text("utf-8"))["version"]
    file.write_text(json.dumps({"version": 1, "ipa": {guides[1]: "a"}}), "utf-8")  # as saved by the first release
    assert client.get(url(book)).json() == got
    file.write_text(json.dumps({"version": version, "ipa": {guides[1]: "a"}}), "utf-8")
    assert list(client.get(url(book)).json()) == [guides[1]]
    page = tmp_store.get_page(book.id, 0)
    page.segments.insert(0, page.segments[0])  # the same ids, but another page script
    monkeypatch.setattr(tmp_store, "get_page", lambda *a: page)
    assert client.get(url(book)).json() == got


def test_api_errors(book, monkeypatch):
    monkeypatch.setattr(pronounce, "available", lambda: False)
    client = TestClient(app)
    r = client.get(url(book))
    assert r.status_code == 503 and "requirements-tts.txt" in r.json()["detail"]
    assert client.get(url(book, script="xx")).status_code == 404
    assert client.get(url(book, page=99)).status_code == 404
    assert client.get("/api/books/nope/pages/0/pronunciation/ne").status_code == 404


def test_only_french_books(tmp_store, sample_pdf):
    b = tmp_store.add_book(sample_pdf.read_bytes(), "sample.pdf", target_lang="es")
    assert TestClient(app).get(url(b)).json() == {}


# ---------------------------------------------------------------- with Piper

needs_piper = pytest.mark.skipif(not pronounce.available(), reason="Piper is not installed")


@needs_piper
def test_espeak_gives_the_reviewed_sounds():
    """The table is only as good as the IPA that reaches it. Linked phrases need a guide, so they are left out."""
    rows = [r for r in REVIEWED if r[0] not in ("Comment allez-vous ?", "Les enfants", "Vous avez", "C'est un ami")]
    for (french, _, nepali), ipa in zip(rows, pronounce.french_ipa([r[0] for r in rows])):
        assert to_nepali(ipa).rstrip("?!") == nepali, french


@needs_piper
def test_sample_lesson(book, tmp_store):
    segments = tmp_store.get_page(book.id, 0).segments
    got = TestClient(app).get(url(book)).json()
    by_text = {s.text: got.get(s.id) for s in segments if s.kind == "phonetic"}
    assert None not in by_text.values()
    assert by_text["koh-mahN-tah-ley-vooh?"] == "कोमाँ तालेभु?"
