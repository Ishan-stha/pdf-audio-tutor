from __future__ import annotations

import json

import pymupdf
import pytest

from app import lang, parse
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


# --- cards: phrase, pronunciation guide, meaning -------------------------------------

def cards(script, target="fr", base="en"):
    """The page's cards as (phrase, guide, meaning)."""
    segs = script.segments
    out = []
    for g in dict.fromkeys(s.group for s in segs if s.group is not None):
        at = [i for i, s in enumerate(segs) if s.group == g]
        assert at == list(range(at[0], at[-1] + 1)), "the segments of a card follow each other"
        guide = next(i for i in at if segs[i].kind == "phonetic")
        out.append((" ".join(segs[i].text for i in at if i < guide), segs[guide].text,
                    " ".join(segs[i].text for i in at if i > guide)))
        assert segs[at[0]].lang == target and all(segs[i].lang == base and segs[i].kind == "text" for i in at if i > guide)
    return out


def loose(script):
    return [s.text for s in script.segments if s.group is None and s.kind != "speaker"]


def read(*paragraphs, carry=None, base="en", target="fr", body=None):
    """Parse a page with these paragraphs (HTML), each far enough from the next to be its own block.
    A paragraph given as (html, size) is set in that type size instead of 12px. The body text size is
    the first paragraph's, unless given."""
    with pymupdf.open() as doc:
        page = doc.new_page(height=1000)
        for i, p in enumerate(paragraphs):
            p, size = p if isinstance(p, tuple) else (p, 12)
            page.insert_htmlbox(pymupdf.Rect(50, 50 + i * 60, 560, 100 + i * 60), f'<p style="font-size:{size}px">{p}</p>')
        body = body or page.get_text("dict")["blocks"][0]["lines"][0]["spans"][0]["size"]
        return parse_page(doc, 0, carry, base=base, target=target, body_size=body, ocr=False)[0]


def test_cards_in_prose(pages):
    assert cards(pages[0]) == [
        ("Bonjour !", "bohN-zhoohr!", "Hello!"),
        ("Bonsoir !", "bohN-swahr!", "Good evening!"),
        ("Je m’appelle Sophie.", "zhuh mah-pehl soh-fee.", "My name is Sophie."),
        ("Comment allez-vous ?", "koh-mahN-tah-ley-vooh?", "How are you? formal"),
        ("Ça va ?", "sah vah?", "How’s it going? informal"),
        ("Très bien, merci.", "treh byaN, mehr-see.", "Very well, thank you."),
        ("Et vous ?", "ey vooh?", "And you?"),
        ("Au revoir !", "oh ruh-vwahr!", "Goodbye!"),
        ("À bientôt !", "ah byaN-toh!", "See you soon!"),
    ]


def test_text_after_a_meaning_is_its_own_segment(pages):
    after = pages[0].segments[-1]
    assert (after.text, after.lang, after.group) == ("is friendlier.", "en", None)
    meaning = pages[0].segments[-2]
    assert meaning.rects[-1][2] <= after.rects[0][0] or meaning.rects[-1][3] <= after.rects[0][1] + 1  # no shared boxes


def test_cards_in_a_dialogue_and_a_word_list(pages):
    assert cards(pages[1]) == [
        ("Bonjour ! Je m’appelle Sophie. J’habite au deuxième étage.",
         "bohN-zhoohr! zhuh mah-pehl soh-fee. zhah-beet oh duh-zyehm ey-tahzh.",
         "Hello! My name is Sophie. I live on the third floor."),
        ("Enchanté, Sophie. Moi, c’est Thomas. Voici ma mère.",
         "ahN-shahN-tey, soh-fee. mwah, seh toh-mah. vwah-see mah mehr.",
         "Nice to meet you, Sophie. I’m Thomas. This is my mother."),
        ("Bienvenue dans l’immeuble, mademoiselle !", "byaN-vuh-new dahN lee-muhbl, mahd-mwah-zehl!",
         "Welcome to the building, miss!"),
        ("Merci beaucoup, madame. À bientôt !", "mehr-see boh-kooh, mah-dahm. ah byaN-toh!",
         "Thank you very much, ma’am. See you soon!"),
        ("le voisin", "luh vwah-zaN", "the neighbour, male"),
        ("la voisine", "lah vwah-zeen", "the neighbour, female"),
        ("l’étage", "ley-tahzh", "the floor"),
    ]
    assert all(s.group is None for s in pages[1].segments if s.kind in ("speaker", "heading"))


def test_guide_without_a_meaning():
    p = read("Friends often say <b>Bonjour</b> (bohN-zhoohr) when they meet in the street.",
             "Use the word <b>merci</b> (mehr-see). (This word is explained again in the next chapter.)")
    assert cards(p) == [("Bonjour", "bohN-zhoohr", ""), ("merci", "mehr-see.", "")]
    assert loose(p) == ["Friends often say", "when they meet in the street.", "Use the word",
                        "This word is explained again in the next chapter."]


def test_only_brackets_right_after_the_meaning_belong_to_it():
    p = read("<b>Salut !</b> (sah-lew-ooh) (Hi!) (informal)",
             "<b>Salut !</b> (sah-lew-ooh) (Hi!). (This word is explained again in the next chapter.)")
    assert [c[2] for c in cards(p)] == ["Hi! informal", "Hi!"]


def test_unrelated_text_stays_out_of_a_card():
    p = read("<b>Nous achetons des tabourets.</b>",
             "<b>le tabouret</b> (luh tah-booh-reh) <i>(the stool)</i>",
             "The name of the town is written here (pohr-lah-vee-ohN) for you.",
             "<b>nos seaux</b> (noh soh-uh)", "<i>his or her</i>",  # the next cell of a table
             "<b>12</b> (dooh-zuh)",
             "<b>Bon</b>", "<b>la tortue</b>", "(lah tohr-tew-uh)")
    assert cards(p) == [("le tabouret", "luh tah-booh-reh", "the stool"), ("nos seaux", "noh soh-uh", ""),
                        ("la tortue", "lah tohr-tew-uh", "")]
    assert "Nous achetons des tabourets." in loose(p) and "his or her" in loose(p)
    assert find(p, "pohr-lah-vee-ohN").group is None  # a guide, but no French before it
    assert find(p, "dooh-zuh").group is None  # a number is no phrase


def test_gender_mark_stays_in_the_card():
    p = read("<b>l’arrosoir</b> (m) (lah-roh-zwah-ruh) <i>(the watering can)</i>")
    assert cards(p) == [("l’arrosoir m", "lah-roh-zwah-ruh", "the watering can")]


@pytest.mark.parametrize(("rest", "meaning"), [
    (": to water", "to water"), (": to water.", "to water."), (" f: to water (a garden)", "f: to water a garden"),
    (": well-known", "well-known"),  # the hyphen of a guide
    (": This word means to water.", ""), (": used to say that you water the plants.", ""),
    (": to water; <b>table</b>", ""),  # another entry in the same line
    (': to water<br><span style="font-size:20px">The garden</span>', ""),  # a heading stays one
    (": mouiller les fleurs du jardin", ""),  # explained in French
])
def test_word_list_with_a_colon(rest, meaning):
    (_, _, found), = cards(read(f"<b>arroser</b> (ah-roh-zeh-uh){rest}", "These are the words of the day."))
    assert found == meaning


def test_meaning_that_looks_like_a_guide_or_french():
    p = read("<b>très célèbre</b> (treh sey-leh-bruh) <i>(well-known)</i>",
             "<b>le soufflé</b> (luh sooh-fleh) <i>(soufflé)</i>",
             "<b>le soufflé au fromage</b> (luh sooh-fleh oh froh-mah-zhuh) <i>(cheesy soufflé)</i>",
             "<b>un tabouret à trois pieds</b> (uhN tah-booh-reh ah trwah pyeh) <i>(three-legged stool)</i>")
    assert [c[2] for c in cards(p)] == ["well-known", "soufflé", "cheesy soufflé", "three-legged stool"]


def test_french_after_a_guide_stays_french():
    p = read("<i>Où sont mes clés ?</i> (ooh sohN mey kley-uh)<br><i>Elles sont dans le tiroir</i> (ehl sohN dahN luh tee-rwahr)",
             "<b>Salut !</b> (sah-lew-ooh) <i>Tu viens avec nous ce soir ?</i> (tew vyaN ah-vehk nooh suh swahr)",
             "<b>Salut !</b> (sah-lew-ooh) <i>Tu viens avec nous ce soir ?</i>",
             "<b>Salut !</b> (sah-lew-ooh) (on le dit surtout entre amis)",
             "<b>le petit vélo</b> (luh puh-tee veh-loh) (le vélo)",
             "<b>la bicyclette</b> (lah bee-see-kleh-tuh) <i>(le vélo)</i>",
             "<b>le tabouret</b> (luh tah-booh-reh) (the stool) (un petit siège sans dossier)")
    assert [c[2] for c in cards(p)] == [""] * 8 + ["the stool"]
    for t in ["Elles sont dans le tiroir", "Tu viens avec nous ce soir ?", "on le dit surtout entre amis", "le vélo", "un petit siège sans dossier"]:
        assert find(p, t).lang == "fr", t


def test_short_phrase_taken_for_english_is_not_a_meaning():
    p = read("<i>Bonsoir madame</i> (bohN-swahr mah-dahm) <i>bonne route</i> (bohn rooht).",
             "<i>Bonsoir madame</i> (bohN-swahr mah-dahm) <i>budget</i> (bew-zheh-uh).")
    assert cards(p) == [("Bonsoir madame", "bohN-swahr mah-dahm", "")] * 2


def test_two_guides_in_a_row():
    p = read("<b>le, la</b> (luh) (lah) are the articles of the language.")
    assert cards(p) == [("le, la", "luh lah", "")]
    p = read("<b>tortue</b> (tohr-tew) (tohr-tur)", "<b>la grange</b> (lah grahN-zhuh) <i>(lah grawn-zhuh)</i>")
    assert [c[1:] for c in cards(p)] == [("tohr-tew tohr-tur", ""), ("lah grahN-zhuh lah grawn-zhuh", "")]


def test_italic_meaning_and_stressed_word():
    p = read("<b>la grange</b> (lah grahN-zhuh) <i>the barn [</i>of a farm]",
             "People say <b>merci</b> (mehr-see) <i>very</i> often here.")
    assert cards(p) == [("la grange", "lah grahN-zhuh", "the barn [of a farm]"), ("merci", "mehr-see", "")]
    assert "very often here." in loose(p)


def test_dialogue_with_plain_translations():
    p = read("<b>Sophie:</b>", "<b>Où est le chat ?</b>", "(ooh eh luh shah-uh?)", "Where is the cat?",
             "<b>Thomas:</b>", "<b>Derrière le banc.</b>", "(deh-ryehr luh bahN.)", "<i>Behind the</i> bench.",
             "<b>Sophie:</b>", "<b>Merci !</b>", "(mehr-see!)",
             "Sophie goes outside and looks for the cat behind the house, under the old trees and next to the wall of the neighbours.")
    assert cards(p) == [("Où est le chat ?", "ooh eh luh shah-uh?", "Where is the cat?"),
                        ("Derrière le banc.", "deh-ryehr luh bahN.", "Behind the bench."), ("Merci !", "mehr-see!", "")]


def test_meaning_in_the_next_block_of_a_turn():
    p = read("<b>Sophie:</b>", "<b>Où est le chat ?</b> (ooh eh luh shah-uh?)", "<i>Where is the cat?</i>", "<b>Thomas:</b>", "<b>Oui.</b>")
    assert cards(p) == [("Où est le chat ?", "ooh eh luh shah-uh?", "Where is the cat?")]


def test_turn_in_several_blocks():
    p = read("<b>Sophie:</b>", "<b>Bonjour !</b>", "<b>Où est le chat ?</b>", "(bohN-zhoohr! ooh eh luh shah?)", "<i>Hello! Where is the cat?</i>",
             "<b>Thomas:</b>", "<b>Je crois qu’il dort</b>", "<b>derrière le banc.</b> (zhuh krwah keel dohr deh-ryehr luh bahN.)",
             "<b>Le vendeur:</b>", "<b>Oui, derrière le banc.</b>", "(wee, deh-ryehr luh bahN, mah-dahm.)")
    assert [c[0] for c in cards(p)] == ["Bonjour ! Où est le chat ?", "Je crois qu’il dort derrière le banc.",
                                        "Oui, derrière le banc."]
    assert find(p, "Oui, derrière le banc.").speaker == "Le vendeur"


def test_word_list_after_a_dialogue():
    """The last speaker stays active until a heading, also on the next page."""
    words = ["<b>Oui !</b>", "<b>le voisin</b> (luh vwah-zaN) <i>(the neighbour)</i>", "<b>le seau</b>", "<b>le tabouret</b> (luh tah-booh-reh)",
             "<i>his or her</i>", "<b>Merci !</b>", "<b>À 8 h</b> (ah weet-uhr)", "<b>la tortue</b>", "<b>le balai</b>", "(luh bah-leh)"]
    expected = [("le voisin", "luh vwah-zaN", "the neighbour"), ("le tabouret", "luh tah-booh-reh", ""),
                ("À 8 h", "ah weet-uhr", ""), ("le balai", "luh bah-leh", "")]
    after = read("<b>Sophie:</b>", "<b>Bonjour !</b>", "<b>Thomas:</b>", *words)
    carried = read(*words, carry=Carry("Thomas", {"Thomas": "m"}))
    for p in (after, carried):
        assert cards(p) == expected and find(p, "le tabouret").speaker == "Thomas"


def test_turn_that_goes_on_after_a_page_break():
    p = read("<b>Où est le chat ?</b>", "(ooh eh luh shah-uh?)", "<i>Where is the cat?</i>", carry=Carry("Thomas", {"Thomas": "m"}))
    assert cards(p) == [("Où est le chat ?", "ooh eh luh shah-uh?", "Where is the cat?")]


def test_cards_in_other_languages():
    p = read("<b>der Eimer</b> (dehr ay-muhr) <i>(the bucket)</i>", "<b>Wo ist meine Tasche?</b> (voh ist may-nuh tah-shuh) <i>Where is my bag?</i>",
             "<b>die Scheune</b> (dee shoy-nuh) (so heißt das Haus für Heu und Stroh)", target="de")
    assert cards(p, "de") == [("der Eimer", "dehr ay-muhr", "the bucket"), ("Wo ist meine Tasche?", "voh ist may-nuh tah-shuh", "Where is my bag?"),
                              ("die Scheune", "dee shoy-nuh", "")]
    assert find(p, "so heißt das Haus für Heu und Stroh").lang == "de"
    p = read("<b>the bucket</b> (ze beu-kett): le seau", "Voici les mots du jour.", base="fr", target="en")
    assert cards(p, "en", "fr") == [("the bucket", "ze beu-kett :", "le seau")]


# --- guides without brackets -----------------------------------------------------------

def test_short_guides_without_brackets_in_a_dialogue():
    """Too short to score as a guide ("ey luh shah?" has no hyphen), but right under a bold phrase."""
    p = read("<b>Sophie:</b>", "<b>Pour ce soir.</b>", "poohr suh swahr.", "<i>For tonight.</i>",
             "<b>Thomas:</b>", "<b>Et le chat ?</b>", "ey luh shah?", "<i>And the cat?</i>")
    for guide in ("poohr suh swahr.", "ey luh shah?"):
        assert find(p, guide).kind == "phonetic", guide
    assert cards(p) == [("Pour ce soir.", "poohr suh swahr.", "For tonight."), ("Et le chat ?", "ey luh shah?", "And the cat?")]


def test_guide_without_brackets_in_a_word_list():
    p = read("<b>tu dors</b> tew dohr <i>you sleep</i>", "<b>le seau</b> luh soh <i>the bucket</i>")
    assert cards(p) == [("tu dors", "tew dohr", "you sleep"), ("le seau", "luh soh", "the bucket")]


def test_guide_and_its_meaning_in_the_same_type():
    p = read("<b>Marc:</b>", "<b>Oui, voilà.</b>", "wee, vwah-lah. Yes, there it is.", "<b>Sophie:</b>", "<b>Merci.</b>")
    assert find(p, "wee, vwah-lah.").kind == "phonetic"
    assert (find(p, "Yes, there it is.").kind, find(p, "Yes, there it is.").lang) == ("text", "en")


@pytest.mark.parametrize("text", [
    "Say <b>merci</b> to see them smile.", "<b>Bonjour</b> they say.", "<b>trois</b> means three.",
    "<b>Le Monde</b> AWiley Brand", "<b>la fête</b> <i>party</i>",
])
def test_plain_english_after_a_bold_phrase_is_no_guide(text):
    p = read(text)
    assert not [s.text for s in p.segments if s.kind == "phonetic"]


# --- speakers named by their role --------------------------------------------------------

def test_role_after_an_article_is_a_speaker():
    p = read("<b>La serveuse:</b>", "<b>Vous désirez ?</b>", "(vooh dey-zee-rey?)", "<i>What would you like?</i>",
             "<b>Marc:</b>", "<b>Un thé.</b>", "(uhN tey.)", "<i>A tea.</i>",
             "<b>Le<br>boulanger:</b>", "<b>Voilà.</b>", "(vwah-lah.)", "<i>Here you are.</i>")  # broken over two lines
    assert {s.name: s.gender for s in p.speakers} == {"La serveuse": "f", "Marc": "m", "Le boulanger": "m"}
    assert [s.text for s in p.segments if s.kind == "speaker"] == ["La serveuse", "Marc", "Le boulanger"]
    assert find(p, "Vous désirez ?").speaker == "La serveuse" and find(p, "Voilà.").speaker == "Le boulanger"


def test_label_after_an_article_that_is_not_a_speaker():
    p = read("<b>Marc:</b>", "<b>Bonjour.</b>", "<b>La note:</b> this word is feminine.", "<b>Sophie:</b>", "<b>Salut.</b>")
    assert [s.text for s in p.segments if s.kind == "speaker"] == ["Marc", "Sophie"]


# --- narration between turns (PER-43) -----------------------------------------------------

def small(html):
    """A dialogue line set smaller than the story around it, as many textbooks do."""
    return (html, 10)


def test_short_narration_in_larger_type_ends_the_turn():
    p = read(small("<b>Sophie:</b>"), small("<b>Un café.</b>"), small("(uhN kah-fey.)"), small("<i>A coffee.</i>"),
             "Later, the cat comes back in.",
             small("<b>Le serveur:</b>"), small("<b>Voilà.</b>"), small("(vwah-lah.)"), small("<i>Here you are.</i>"), body=12)
    assert find(p, "A coffee.").speaker == "Sophie"
    later = find(p, "Later, the cat comes back in.")
    assert (later.kind, later.speaker) == ("text", None)
    assert find(p, "Voilà.").speaker == "Le serveur"


def test_short_narration_in_larger_type_ends_a_turn_from_the_page_before():
    p = read(small("<b>Voilà.</b>"), "Later, the cat comes back in.", carry=Carry("Sophie", {"Sophie": "f"}, label_size=10), body=12)
    assert find(p, "Voilà.").speaker == "Sophie"
    later = find(p, "Later, the cat comes back in.")
    assert (later.kind, later.speaker) == ("text", None)


def test_plain_line_in_the_type_of_the_dialogue_stays_in_the_turn():
    p = read(small("<b>Sophie:</b>"), small("<b>Un café.</b>"), small("A coffee."), small("<b>Thomas:</b>"), small("<b>Oui.</b>"), body=12)
    assert find(p, "A coffee.").speaker == "Sophie"


def test_speaker_named_by_surname_only_takes_the_gender_of_the_titled_one():
    p = read("<b>Mr. Zorglub:</b>", "<b>Bonjour.</b>", "<b>Zorglub:</b>", "<b>Une chambre, s’il vous plaît.</b>")
    assert {s.name: (s.gender, s.reason) for s in p.speakers}["Zorglub"] == ("m", "same surname")


@pytest.mark.parametrize("after", ["(ah-bah). ", "(ah-bah): ", "(the stool) ", "stool "])
def test_cards_take_linear_time(after, monkeypatch):
    """A crafted page must not keep the server busy: twice the text is about twice the work."""
    text = parse.Run.text.fget
    read_chars = 0

    def counted(run):
        nonlocal read_chars
        t = text(run)
        read_chars += len(t)
        return t

    def run(t, **kw):
        return parse.Run([parse.Char(c, (0, 0, 1, 1), 0, False, False, 12) for c in t], 0, False, False, False, **kw)

    monkeypatch.setattr(parse.Run, "text", property(counted))
    work = []
    for n in (500, 1000):
        read_chars = 0
        runs = [run("Bonjour ", kind="text", lang="fr"), run("(bohN-zhoohr) ", paren=True, kind="phonetic", lang="fr")]
        for _ in range(n):
            r = run(after, paren=after[0] == "(", kind="phonetic" if "-" in after else "text", lang="fr" if "-" in after else "en")
            r.italic = not r.paren
            runs.append(r)
        parse._cards(runs, "en", "fr", ("en", "fr"))
        work.append(read_chars)
    assert work[1] < 2.5 * work[0]


# --- saved pages -----------------------------------------------------------------------

def test_page_saved_by_an_older_parser_is_read_again(tmp_store, sample_pdf, monkeypatch):
    book = tmp_store.add_book(sample_pdf.read_bytes(), "sample.pdf")
    for n in (0, 1):
        file = tmp_store.BOOKS / book.id / "pages" / f"{n}.json"
        page = tmp_store.get_page(book.id, n)
        old = json.loads(file.read_text("utf-8"))
        del old["parser"]  # as saved before there was a version
        old["script"]["segments"] = []
        old["carry"]["speaker"] = "Nobody"
        file.write_text(json.dumps(old), "utf-8")
    # page 2 first: it must not start from the dialogue state that the older parser saved with page 1
    started = []
    monkeypatch.setattr(tmp_store, "parse_page", lambda doc, i, carry=None, **kw: started.append((i, carry and carry.speaker)) or parse_page(doc, i, carry, **kw))
    assert tmp_store.get_page(book.id, 1) == page
    assert started == [(0, None), (1, None)]
    assert tmp_store.get_page(book.id, 0).segments
    monkeypatch.setattr(tmp_store, "parse_page", None)  # only once
    assert tmp_store.get_page(book.id, 0).segments and tmp_store.get_page(book.id, 1) == page


def test_text_read_with_ocr_is_kept_while_there_is_no_ocr(tmp_store, sample_pdf, monkeypatch):
    from app import ocr, pronounce

    monkeypatch.setattr(ocr, "engine", lambda: None)
    book = tmp_store.add_book(sample_pdf.read_bytes(), "sample.pdf")
    file = tmp_store.BOOKS / book.id / "pages" / "2.json"
    old = {"script": tmp_store.get_page(book.id, 1).model_dump() | {"page": 2, "source": "ocr"}, "carry": {"speaker": "Sophie", "genders": {}}}
    file.write_text(json.dumps(old), "utf-8")
    assert tmp_store.get_page(book.id, 2).model_dump() == old["script"]
    assert json.loads(file.read_text("utf-8")) == json.loads(json.dumps(old))  # to be read again once there is OCR

    # The pronunciation made for the old segments is not used for the new ones, which can have the same ids.
    monkeypatch.setattr(pronounce, "french_ipa", lambda texts: ["la" for _ in texts])
    monkeypatch.setattr(pronounce, "fit", lambda ipa, guide: ipa)
    kept = pronounce.page_guides(book.id, 2, "ne", tmp_store.BOOKS)
    monkeypatch.setattr(pronounce, "french_ipa", lambda texts: ["" for _ in texts])
    assert kept and pronounce.page_guides(book.id, 2, "ne", tmp_store.BOOKS) == kept
    new = old["script"] | {"segments": old["script"]["segments"][:-1]}
    file.write_text(json.dumps(old | {"parser": parse.PARSER_VERSION, "script": new}), "utf-8")
    assert pronounce.page_guides(book.id, 2, "ne", tmp_store.BOOKS) == {}


def test_page_file_is_replaced_in_one_step(tmp_store, sample_pdf, monkeypatch):
    book = tmp_store.add_book(sample_pdf.read_bytes(), "sample.pdf")
    page = tmp_store.get_page(book.id, 0)
    file = tmp_store.BOOKS / book.id / "pages" / "0.json"
    file.write_text(file.read_text("utf-8")[:500], "utf-8")  # as left by a crash
    assert tmp_store.get_page(book.id, 0) == page
    good = file.read_text("utf-8")

    def busy(a, b):
        raise PermissionError

    monkeypatch.setattr(tmp_store.os, "replace", busy)  # Windows, while someone reads the file
    tmp_store.save_json(file, {})
    assert file.read_text("utf-8") == good and [f.name for f in file.parent.iterdir()] == ["0.json"]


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
    ("La serveuse", "", None, "f"),
    ("Le boulanger", "", ["Je suis désolée."], "m"),  # the article of the role is stronger evidence
    ("La Fontaine", "", None, None),  # a name, not an article and a role
    # PER-43: everyday short forms, roles as the label, and what the scene says.
    ("Mike", "", None, "m"),
    ("Judy", "", None, "f"),
    ("Girl", "", None, "f"),
    ("Boy", "", None, "m"),
    ("L’employée", "", None, "f"),
    ("L’employé", "", None, "m"),
    ("L’artiste", "", None, None),
    ("Captain", "", None, None),
    ("Odile", "Odile calls her cousin. Claire and her husband Paul invite Odile for dinner.", None, "f"),  # Paul is the husband
    ("Robin", "Robin waits at the station with a big bag. She checks her ticket again.", None, "f"),
    ("Zed", "Zed waits while Madame Rivet reads the letter. She smiles.", None, None),  # "she" is Madame Rivet
    ("Zed", "Zed waves. Then the children sing. Later he leaves.", None, None),  # too far from the name
])
def test_guess_gender(name, context, said, expected):
    assert guess_gender(name, context, said)[0] == expected
