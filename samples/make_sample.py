"""Build sample-french-lesson.pdf: a short, original French lesson in textbook style.

It exists so the project can be tested, demoed and shown on GitHub without any
copyrighted book. Pages:
  1  English explanations with bold French phrases, (phonetic guides) and italic translations
  2  A dialogue between three speakers
  3  Page 2 again as a picture only, to stand in for a scanned page (needs OCR)

Run:  python samples/make_sample.py
"""
from __future__ import annotations

from pathlib import Path

import pymupdf

OUT = Path(__file__).with_name("sample-french-lesson.pdf")
CSS = """
body { font-family: serif; font-size: 12pt; line-height: 1.45; }
h1 { font-family: sans-serif; font-size: 22pt; margin: 0 0 8pt 0; }
h2 { font-family: sans-serif; font-size: 16pt; margin: 14pt 0 6pt 0; }
p { margin: 0 0 8pt 0; }
.talk { font-family: sans-serif; font-size: 10.5pt; border: 1pt solid black; padding: 8pt; }
.talk p { margin: 0 0 2pt 0; }
"""

PAGE1 = """
<h1>Chapter 1: Saying Hello</h1>
<p>The first word every learner needs is <b>Bonjour !</b> (bohN-zhoohr!) <i>(Hello!)</i>. You can use it all day,
with anyone. In the evening, switch to <b>Bonsoir !</b> (bohN-swahr!) <i>(Good evening!)</i>.</p>
<p>When you meet someone for the first time, introduce yourself with
<b>Je m’appelle Sophie.</b> (zhuh mah-pehl soh-fee.) <i>(My name is Sophie.)</i></p>
<h2>Asking how someone is</h2>
<p>French has a formal and an informal way to ask this question. Use the formal one with strangers and colleagues:</p>
<p><b>Comment allez-vous ?</b> (koh-mahN-tah-ley-vooh?) <i>(How are you?)</i> (formal)</p>
<p><b>Ça va ?</b> (sah vah?) <i>(How’s it going?)</i> (informal)</p>
<p>The usual answer is <b>Très bien, merci.</b> (treh byaN, mehr-see.) <i>(Very well, thank you.)</i>
To return the question, add <b>Et vous ?</b> (ey vooh?) <i>(And you?)</i>.</p>
<h2>Saying goodbye</h2>
<p>When you leave, say <b>Au revoir !</b> (oh ruh-vwahr!) <i>(Goodbye!)</i>. If you expect to see the person
again soon, <b>À bientôt !</b> (ah byaN-toh!) <i>(See you soon!)</i> is friendlier.</p>
"""

PAGE2 = """
<h2>Talking the Talk</h2>
<div class="talk">
<p>Sophie Martin meets her new neighbour Thomas and his mother, Madame Durand, on the stairs.</p>
<p><b>Sophie:</b></p>
<p><b>Bonjour ! Je m’appelle Sophie. J’habite au deuxième étage.</b></p>
<p>bohN-zhoohr! zhuh mah-pehl soh-fee. zhah-beet oh duh-zyehm ey-tahzh.</p>
<p><i>Hello! My name is Sophie. I live on the third floor.</i></p>
<p><b>Thomas:</b></p>
<p><b>Enchanté, Sophie. Moi, c’est Thomas. Voici ma mère.</b></p>
<p>ahN-shahN-tey, soh-fee. mwah, seh toh-mah. vwah-see mah mehr.</p>
<p><i>Nice to meet you, Sophie. I’m Thomas. This is my mother.</i></p>
<p><b>Madame Durand:</b></p>
<p><b>Bienvenue dans l’immeuble, mademoiselle !</b></p>
<p>byaN-vuh-new dahN lee-muhbl, mahd-mwah-zehl!</p>
<p><i>Welcome to the building, miss!</i></p>
<p><b>Sophie:</b></p>
<p><b>Merci beaucoup, madame. À bientôt !</b></p>
<p>mehr-see boh-kooh, mah-dahm. ah byaN-toh!</p>
<p><i>Thank you very much, ma’am. See you soon!</i></p>
</div>
<h2>Words to know</h2>
<p><b>le voisin</b> (luh vwah-zaN) <i>(the neighbour, male)</i></p>
<p><b>la voisine</b> (lah vwah-zeen) <i>(the neighbour, female)</i></p>
<p><b>l’étage</b> (ley-tahzh) <i>(the floor)</i></p>
"""


def build(out: Path = OUT) -> Path:
    doc = pymupdf.open()
    for html in (PAGE1, PAGE2):
        page = doc.new_page(width=612, height=792)
        page.insert_htmlbox(pymupdf.Rect(60, 60, 552, 740), html, css=CSS)
    # A "scanned" copy of page 2: the page drawn as an image, with no text layer.
    pix = doc[1].get_pixmap(dpi=150)
    scan = doc.new_page(width=612, height=792)
    scan.insert_image(scan.rect, pixmap=pix)
    doc.set_metadata({"title": "Sample French Lesson", "author": "PDF Audio Tutor sample"})
    doc.save(out, garbage=4, deflate=True)
    return out


if __name__ == "__main__":
    print(f"wrote {build()}")
