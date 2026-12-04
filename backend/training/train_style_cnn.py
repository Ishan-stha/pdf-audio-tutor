"""Train the word font-style CNN (regular / bold / italic / bold-italic) on synthetic word images.

Data: single words rendered with PIL from Windows font families that have the four styles, then
degraded like scanned / OCR'd pages (loose boxes, rotation, blur, noise, contrast, JPEG, low
resolution, grey paper, binarisation). Some families are held out completely, so the validation
accuracy measures generalisation to fonts the model never saw. Validation also uses held-out words.

Writes:  backend/app/weights/style_cnn.pt  (state_dict + config)   and   docs/style-cnn.md (report)

Run from the repo root (CPU, about 10-15 min with the defaults):
    backend/.venv/Scripts/python backend/training/train_style_cnn.py
Options: --fonts-dir C:/Windows/Fonts --epochs 12 --samples-per-epoch 32000 --out ... --seed 0
"""
from __future__ import annotations

import argparse
import math
import os
import random
import sys
import time
from collections import deque
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
import torch
from PIL import Image, ImageDraw, ImageFont
from torch import nn
from torch.utils.data import DataLoader, Dataset

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.style_cnn import CLASSES, HEIGHT, WIDTH, build_model, preprocess  # noqa: E402

# ------------------------------------------------------------------------------------------ fonts
# family -> (kind, [regular, bold, italic, bold-italic]); a file may be "name.ttc#index"; None = missing style.
FAMILIES: dict[str, tuple[str, list[str | None]]] = {
    "Arial": ("sans", ["arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf"]),
    "Times New Roman": ("serif", ["times.ttf", "timesbd.ttf", "timesi.ttf", "timesbi.ttf"]),
    "Georgia": ("serif", ["georgia.ttf", "georgiab.ttf", "georgiai.ttf", "georgiaz.ttf"]),
    "Verdana": ("sans", ["verdana.ttf", "verdanab.ttf", "verdanai.ttf", "verdanaz.ttf"]),
    "Calibri": ("sans", ["calibri.ttf", "calibrib.ttf", "calibrii.ttf", "calibriz.ttf"]),
    "Cambria": ("serif", ["cambria.ttc#0", "cambriab.ttf", "cambriai.ttf", "cambriaz.ttf"]),
    "Segoe UI": ("sans", ["segoeui.ttf", "segoeuib.ttf", "segoeuii.ttf", "segoeuiz.ttf"]),
    "Consolas": ("mono", ["consola.ttf", "consolab.ttf", "consolai.ttf", "consolaz.ttf"]),
    "Trebuchet MS": ("sans", ["trebuc.ttf", "trebucbd.ttf", "trebucit.ttf", "trebucbi.ttf"]),
    "Constantia": ("serif", ["constan.ttf", "constanb.ttf", "constani.ttf", "constanz.ttf"]),
    "Corbel": ("sans", ["corbel.ttf", "corbelb.ttf", "corbeli.ttf", "corbelz.ttf"]),
    "Candara": ("sans", ["candara.ttf", "candarab.ttf", "candarai.ttf", "candaraz.ttf"]),
    "Palatino Linotype": ("serif", ["pala.ttf", "palab.ttf", "palai.ttf", "palabi.ttf"]),
    "Bookman Old Style": ("serif", ["bookos.ttf", "bookosb.ttf", "bookosi.ttf", "bookosbi.ttf"]),
    "Book Antiqua": ("serif", ["bkant.ttf", "antquab.ttf", "antquai.ttf", "antquabi.ttf"]),
    "Garamond": ("serif", ["gara.ttf", "garabd.ttf", "garait.ttf", None]),
    "Century Gothic": ("sans", ["gothic.ttf", "gothicb.ttf", "gothici.ttf", "gothicbi.ttf"]),
    "Lucida Sans": ("sans", ["lsans.ttf", "lsansd.ttf", "lsansi.ttf", "lsansdi.ttf"]),
    "Gill Sans MT": ("sans", ["gil_____.ttf", "gilb____.ttf", "gili____.ttf", "gilbi___.ttf"]),
    "Courier New": ("mono", ["cour.ttf", "courbd.ttf", "couri.ttf", "courbi.ttf"]),
    "Rockwell": ("serif", ["rock.ttf", "rockb.ttf", "rocki.ttf", "rockbi.ttf"]),
    "Tw Cen MT": ("sans", ["tcm_____.ttf", "tcb_____.ttf", "tcmi____.ttf", "tcbi____.ttf"]),
    "Perpetua": ("serif", ["per_____.ttf", "perb____.ttf", "peri____.ttf", "perbi___.ttf"]),
    "Franklin Gothic": ("sans", ["frabk.ttf", "fradm.ttf", "frabkit.ttf", "fradmit.ttf"]),
    "Bell MT": ("serif", ["bell.ttf", "bellb.ttf", "belli.ttf", None]),
    "Tahoma": ("sans", ["tahoma.ttf", "tahomabd.ttf", None, None]),
}
# Never trained on: two serif and two sans families, to measure generalisation to unseen fonts.
HELD_OUT = ["Georgia", "Bookman Old Style", "Verdana", "Trebuchet MS"]


def find_fonts(fonts_dir: Path) -> dict[str, list[tuple[str, int] | None]]:
    """family -> [(path, ttc index) or None] * 4, for the files that exist (case-insensitive)."""
    try:
        files = {p.name.lower(): p for p in fonts_dir.iterdir() if p.is_file()}
    except OSError:
        files = {}
    found: dict[str, list[tuple[str, int] | None]] = {}
    for fam, (_kind, names) in FAMILIES.items():
        styles: list[tuple[str, int] | None] = []
        for name in names:
            entry = None
            if name:
                fname, _, idx = name.partition("#")
                p = files.get(fname.lower())
                if p is not None:
                    try:
                        ImageFont.truetype(str(p), 20, index=int(idx or 0)).getbbox("Ag")
                        entry = (str(p), int(idx or 0))
                    except Exception:
                        entry = None
            styles.append(entry)
        if sum(s is not None for s in styles) >= 2:
            found[fam] = styles
    return found


# ------------------------------------------------------------------------------------------ words
ENGLISH = """the a an and or but of to in on at for with from by about as into like through after over between
out against during without before under around among hello goodbye evening morning night thank you very much
please welcome sorry excuse how are what where when why who which this that these those my your his her our their
name is am was were be been being have has had do does did say says said go goes went see saw seen know think
take come want look use find give tell work call try ask need feel become leave put mean keep let begin seem help
talk turn start show hear play run move live believe hold bring happen write provide sit stand lose pay meet
include continue set learn change lead understand watch follow stop create speak read allow add spend grow open
walk win offer remember love consider appear buy wait serve die send expect build stay fall cut reach kill remain
neighbour neighbor building floor stairs mother father brother sister friend teacher student house street city
coffee bread cheese wine water breakfast lunch dinner train station ticket left right first second third fourth
little big small large good bad new old young happy tired formal informal question answer lesson chapter page
example exercise grammar vocabulary pronunciation translation sentence phrase word letter sound accent dialogue
male female miss madam sir everyone anyone someone always never often sometimes today tomorrow yesterday soon
again later now here there nice meet beautiful weather Monday Tuesday Paris London France English French""".split()

FRENCH = """bonjour bonsoir salut merci beaucoup oui non très bien comment allez vous ça va et toi moi je tu il elle
nous ils elles on suis es est sommes êtes sont ai as avons avez ont m’appelle appelle habite deuxième troisième
étage enchanté enchantée voici voilà ma mère père frère sœur cœur œuf bienvenue dans immeuble mademoiselle madame
monsieur au revoir à bientôt demain aujourd’hui hier soir matin après-midi été hiver printemps automne où quand
pourquoi qui quoi combien parce que français anglaise anglais école élève professeur café thé pain fromage vin eau
gâteau château fenêtre forêt tête fête hôpital hôtel île naïve noël garçon français leçon reçu déjà voilà
là où goût août dîner déjeuner petit-déjeuner s’il plaît pardon excusez-moi désolé désolée heureux heureuse
fatigué fatiguée grand grande petit petite nouveau nouvelle vieux vieille jeune beau belle joli jolie rue ville
gare billet gauche droite tout droit voisin voisine famille enfant enfants maison appartement chambre cuisine
salle bains porte clé clef escalier ascenseur rez-de-chaussée premier première numéro téléphone adresse
élégant épicerie boulangerie pâtisserie crème brûlée crêpe mûr sûr où règle très près après élève fièvre
lumière première dernière chère père mère frère être fête forêt prêt même bête rêve côte hôte drôle rôle
nôtre vôtre bientôt plutôt aussitôt maïs naïf égoïste haïr Noël Joël canoë""".split()

ELISION = ["l’", "d’", "c’", "n’", "j’", "qu’", "s’", "m’", "l'", "d'", "c'", "n'", "j'", "qu'"]
VOWEL_WORDS = """étage immeuble école élève est habite appelle hôtel île enfant appartement adresse ami amie heure
eau été hiver ascenseur escalier un une avez avons ai accord origine aime anglais""".split()
EXTRA_FR = ["n’est-ce", "est-ce", "qu’est-ce", "c’est", "c'est", "aujourd’hui", "jusqu’à", "lorsqu’il",
            "Qu’est-ce", "s’appelle", "t’appelles", "allez-vous", "vas-tu", "y a-t-il", "peut-être",
            "Monsieur", "Mme", "M.", "Mlle", "1er", "2e", "3ème", "10h30", "1990", "15", "€"]

SYLLABLES = """bohN zhoohr bohN swahr mah dahm zhuh pehl soh fee koh mahN tah ley vooh sah vah treh byaN mehr see
ey oh ruh vwahr ah toh zhah beet duh zyehm tahzh ahN shahN tey mwah seh mah lee muhbl mahd zehl boh kooh new
luh zaN lah zeen eel ehl noo seh-t poor kwah kahN fray kay zuhn deuh trwah kahtr sank sees seht weet nuhf dees
bwah drwah gohsh ahN-shahN-tey syuh myuh lyuh zhoor nwee ahN-glay frahN-say""".split()


def build_words(seed: int) -> list[str]:
    """A few hundred base words: English, French (accents, elisions) and pronunciation respellings."""
    rng = random.Random(seed)
    words = set(ENGLISH) | set(FRENCH) | set(EXTRA_FR)
    for _ in range(150):
        words.add(rng.choice(ELISION) + rng.choice(VOWEL_WORDS))
    for _ in range(260):  # respellings like bohN-zhoohr, mah-dahm, ahN-shahN-tey
        n = rng.choice([1, 1, 2, 2, 2, 3, 3, 4])
        words.add("-".join(rng.choice(SYLLABLES) for _ in range(n)))
    return sorted(w for w in words if w.strip())


def decorate(word: str, rng: random.Random) -> str:
    """Case changes and the punctuation that sticks to words in textbooks: (Hello!), bohN-zhoohr!, etc."""
    r = rng.random()
    if r < 0.15:
        word = word[:1].upper() + word[1:]
    elif r < 0.19:
        word = word.upper()
    r = rng.random()
    if r < 0.25:
        word += rng.choice([",", ".", "!", "?", ":", ";", ".)", "!)", "?)", ")", "…"])
    if rng.random() < 0.12:
        word = "(" + word + ("" if word.endswith(")") else ")")
    if rng.random() < 0.04:
        word = rng.choice(["«", "“", "\""]) + word + rng.choice(["»", "”", "\""])
    if rng.random() < 0.02:
        word = rng.choice(["!", "?", "–", "à", "a", "y", "1", "et", "(", ")"])
    return word


# ------------------------------------------------------------------------------------------ rendering
@lru_cache(maxsize=4096)
def _font(path: str, index: int, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size, index=index)


@lru_cache(maxsize=512)
def _x_height_ratio(path: str, index: int) -> float:
    f = _font(path, index, 100)
    l, t, r, b = f.getbbox("x", anchor="ls")
    return max(0.3, min(0.7, -t / 100.0))


def render_sample(text: str, font_file: tuple[str, int], rng: np.random.Generator, augment: bool = True) -> np.ndarray:
    """Render `text` and return a crop (uint8 gray) of it, as an OCR word box would cut it from a page."""
    path, index = font_file
    xh = float(np.exp(rng.uniform(np.log(8.0), np.log(40.0))))  # x-height in pixels
    size = max(8, int(round(xh / _x_height_ratio(path, index))))
    font = _font(path, index, size)
    ascent, descent = font.getmetrics()
    l, t, r, b = font.getbbox(text, anchor="ls")
    if r - l < 1:
        text, (l, t, r, b) = "x", font.getbbox("x", anchor="ls")
    m = int(size * 0.9) + 8
    W, H = int(r - l) + 2 * m, int(ascent + descent) + 2 * m
    canvas = Image.new("L", (W, H), 0)
    base_x, base_y = m - l, m + ascent
    ImageDraw.Draw(canvas).text((base_x, base_y), text, font=font, fill=255, anchor="ls")
    a = np.asarray(canvas, np.float32) / 255.0  # ink coverage

    if augment and rng.random() < 0.9:  # slight page skew
        ang = rng.uniform(-1.5, 1.5)
        M = cv2.getRotationMatrix2D((W / 2, H / 2), ang, 1.0)
        a = cv2.warpAffine(a, M, (W, H), flags=cv2.INTER_LINEAR, borderValue=0)

    # the word box: either the font line box (like a PDF text layer) or the ink box plus OCR-like slack
    ink_x0, ink_x1 = base_x + l, base_x + r
    if not augment:
        x0, x1 = ink_x0 - 0.15 * xh, ink_x1 + 0.15 * xh
        y0, y1 = base_y - ascent, base_y + descent
    elif rng.random() < 0.4:
        x0 = ink_x0 - rng.uniform(-0.05, 0.4) * xh
        x1 = ink_x1 + rng.uniform(-0.05, 0.4) * xh
        y0 = base_y - ascent * rng.uniform(0.85, 1.15)
        y1 = base_y + descent * rng.uniform(0.7, 1.3)
    else:
        x0 = ink_x0 - rng.uniform(-0.08, 0.7) * xh
        x1 = ink_x1 + rng.uniform(-0.08, 0.7) * xh
        y0 = base_y + t - rng.uniform(-0.08, 0.7) * xh
        y1 = base_y + b + rng.uniform(-0.08, 0.6) * xh
    x0, x1 = int(max(0, math.floor(x0))), int(min(W, math.ceil(x1)))
    y0, y1 = int(max(0, math.floor(y0))), int(min(H, math.ceil(y1)))
    if x1 - x0 < 3 or y1 - y0 < 3:
        x0, y0, x1, y1 = 0, 0, W, H
    a = a[y0:y1, x0:x1]

    if not augment:
        return np.clip(255.0 * (1.0 - a), 0, 255).astype(np.uint8)

    # paper and ink colours
    paper = rng.uniform(150, 235) if rng.random() < 0.2 else rng.uniform(215, 255)
    ink = rng.uniform(0, 90)
    img = paper * (1.0 - a) + ink * a
    h, w = img.shape
    if rng.random() < 0.15:  # uneven lighting
        img = img + np.linspace(rng.uniform(-25, 25), rng.uniform(-25, 25), w)[None, :]
    if rng.random() < 0.35:  # low-resolution scan: downscale and back up
        f = max(rng.uniform(0.45, 0.9), min(0.95, 7.0 / xh))
        small = cv2.resize(img, (max(2, int(w * f)), max(2, int(h * f))), interpolation=cv2.INTER_AREA)
        img = cv2.resize(small, (w, h), interpolation=[cv2.INTER_LINEAR, cv2.INTER_CUBIC, cv2.INTER_NEAREST][rng.integers(3)])
    if rng.random() < 0.5:
        sigma = rng.uniform(0.2, 0.4 + 0.04 * xh)
        img = cv2.GaussianBlur(img, (0, 0), sigma)
    if rng.random() < 0.6:
        img = img + rng.normal(0, rng.uniform(2, 16), img.shape)
    if rng.random() < 0.5:  # contrast / brightness / gamma
        img = (img - 128) * rng.uniform(0.6, 1.2) + 128 + rng.uniform(-25, 25)
        img = 255.0 * (np.clip(img, 0, 255) / 255.0) ** rng.uniform(0.7, 1.4)
    img = np.clip(img, 0, 255).astype(np.uint8)
    if rng.random() < 0.08:  # bitonal scan
        _, img = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if rng.random() < 0.4:
        ok, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, int(rng.integers(25, 92))])
        if ok:
            img = cv2.imdecode(enc, cv2.IMREAD_GRAYSCALE)
    if rng.random() < 0.15:  # a scan read as colour
        img = np.repeat(img[:, :, None], 3, axis=2)
    return img


class WordStyles(Dataset):
    """Deterministic synthetic samples: item i is rendered from a generator seeded with (seed, i)."""

    def __init__(self, fonts: dict[str, list], families: list[str], words: list[str], n: int,
                 seed: int, augment: bool = True) -> None:
        self.fonts, self.families, self.words = fonts, families, words
        self.n, self.seed, self.augment = n, seed, augment

    def __len__(self) -> int:
        return self.n

    def __getitem__(self, i: int):
        rng = np.random.default_rng([self.seed, i])
        prng = random.Random(int(rng.integers(1 << 62)))
        label = int(rng.integers(4))
        fams = [f for f in self.families if self.fonts[f][label] is not None]
        fam = fams[int(rng.integers(len(fams)))]
        text = decorate(self.words[int(rng.integers(len(self.words)))], prng)
        crop = render_sample(text, self.fonts[fam][label], rng, self.augment)
        x = preprocess(crop)
        return torch.from_numpy(x[None]), label, self.families.index(fam)


def recalibrate_bn(model: nn.Module, batches) -> None:
    """Recompute BatchNorm running statistics as a plain average over recent training batches.

    With a high learning rate the exponential running averages lag behind the weights and the
    eval-mode accuracy swings wildly between epochs; a fresh average for the current weights fixes it.
    """
    bns = [m for m in model.modules() if isinstance(m, nn.BatchNorm2d)]
    for m in bns:
        m.reset_running_stats()
        m.momentum = None  # cumulative average
    model.train()
    with torch.no_grad():
        for x in batches:
            model(x)
    for m in bns:
        m.momentum = 0.1


def _worker_init(_):
    torch.set_num_threads(1)
    cv2.setNumThreads(1)


# ------------------------------------------------------------------------------------------ evaluation
def confusion(y: np.ndarray, p: np.ndarray, k: int = 4) -> np.ndarray:
    cm = np.zeros((k, k), np.int64)
    np.add.at(cm, (y, p), 1)
    return cm


def metrics_text(y: np.ndarray, p: np.ndarray, title: str) -> str:
    cm = confusion(y, p)
    acc = float((y == p).mean())
    bold_acc = float(((y % 2) == (p % 2)).mean())   # classes: 0 reg, 1 bold, 2 italic, 3 bold-italic
    ital_acc = float(((y >= 2) == (p >= 2)).mean())
    lines = [f"**{title}**: accuracy {acc:.1%} (n={len(y)}); bold yes/no {bold_acc:.1%}, italic yes/no {ital_acc:.1%}",
             "", "| class | precision | recall | n |", "|---|---|---|---|"]
    for c, name in enumerate(CLASSES):
        prec = cm[c, c] / max(1, cm[:, c].sum())
        rec = cm[c, c] / max(1, cm[c, :].sum())
        lines.append(f"| {name} | {prec:.1%} | {rec:.1%} | {cm[c, :].sum()} |")
    lines += ["", "Confusion matrix (rows = true, columns = predicted):", "",
              "| true \\ pred | " + " | ".join(CLASSES) + " |", "|---" * (len(CLASSES) + 1) + "|"]
    for c, name in enumerate(CLASSES):
        lines.append(f"| {name} | " + " | ".join(str(v) for v in cm[c]) + " |")
    return "\n".join(lines)


def per_family(y, p, fam, families) -> str:
    rows = []
    for i, f in enumerate(families):
        m = fam == i
        if m.any():
            rows.append(f"{f} {float((y[m] == p[m]).mean()):.1%}")
    return ", ".join(rows)


def sample_pdf_check(pdf: Path, weights: Path, seed: int) -> str:
    """Classify the words of page 1 of the sample PDF (true styles from its text layer), clean and degraded."""
    import pymupdf

    from app import style_cnn

    style_cnn.WEIGHTS, style_cnn._model = Path(weights), None  # load the weights just written
    doc = pymupdf.open(pdf)
    page = doc[0]
    spans = []
    for blk in page.get_text("dict")["blocks"]:
        for ln in blk.get("lines", []):
            for s in ln["spans"]:
                if s["text"].strip():
                    spans.append((pymupdf.Rect(s["bbox"]), bool(s["flags"] & 16), bool(s["flags"] & 2)))
    boxes, truth = [], []
    for x0, y0, x1, y1, text, *_ in page.get_text("words"):
        r = pymupdf.Rect(x0, y0, x1, y1)
        best = max(spans, key=lambda s: (s[0] & r).get_area(), default=None)
        if best is None or (best[0] & r).get_area() <= 0:
            continue
        truth.append((best[1], best[2]))
        k = 200 / 72
        boxes.append((int(x0 * k), int(y0 * k), int(math.ceil(x1 * k)), int(math.ceil(y1 * k))))
    pix = page.get_pixmap(dpi=200, colorspace=pymupdf.csRGB, alpha=False)
    img = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3).copy()
    rng = np.random.default_rng(seed)
    deg = cv2.GaussianBlur(img.astype(np.float32), (0, 0), 1.0) + rng.normal(0, 12, img.shape)
    deg = np.clip(deg, 0, 255).astype(np.uint8)
    ok, enc = cv2.imencode(".jpg", deg, [cv2.IMWRITE_JPEG_QUALITY, 60])
    deg = cv2.imdecode(enc, cv2.IMREAD_COLOR)
    out = []
    to_cls = {(False, False): 0, (True, False): 1, (False, True): 2, (True, True): 3}
    y = np.array([to_cls[t] for t in truth])
    for name, im in (("clean 200 DPI render", img), ("degraded (blur 1.0 px, noise 12, JPEG q60)", deg)):
        t0 = time.time()
        res = style_cnn.classify_words(im, boxes)
        dt = time.time() - t0
        p = np.array([to_cls[(b, i)] for b, i, _ in res])
        out.append(metrics_text(y, p, f"Sample page 1, {name}, {len(boxes)} words, {dt * 1000:.0f} ms"))
    return "\n\n".join(out)


# ------------------------------------------------------------------------------------------ main
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fonts-dir", default="C:/Windows/Fonts")
    ap.add_argument("--epochs", type=int, default=12)
    ap.add_argument("--samples-per-epoch", type=int, default=32000)
    ap.add_argument("--batch-size", type=int, default=128)
    ap.add_argument("--lr", type=float, default=3e-3)
    ap.add_argument("--val-samples", type=int, default=4000)
    ap.add_argument("--workers", type=int, default=min(6, max(1, (os.cpu_count() or 2) // 3)))
    ap.add_argument("--threads", type=int, default=min(12, max(1, (os.cpu_count() or 2) // 2)))
    ap.add_argument("--out", default=str(ROOT / "backend" / "app" / "weights" / "style_cnn.pt"))
    ap.add_argument("--report", default=str(ROOT / "docs" / "style-cnn.md"))
    ap.add_argument("--sample-pdf", default=str(ROOT / "samples" / "sample-french-lesson.pdf"))
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--widths", default="16,32,48,96", help="channels of the 4 conv stages")
    args = ap.parse_args()

    torch.manual_seed(args.seed)
    torch.set_num_threads(args.threads)
    fonts = find_fonts(Path(args.fonts_dir))
    held = [f for f in HELD_OUT if f in fonts]
    train_fams = [f for f in fonts if f not in held]
    if not train_fams or not held:
        sys.exit(f"Need fonts for training and held-out validation; found {sorted(fonts)} in {args.fonts_dir}")
    words = build_words(args.seed)
    rng = random.Random(args.seed)
    shuffled = words[:]
    rng.shuffle(shuffled)
    n_val = len(words) // 6
    val_words, train_words = sorted(shuffled[:n_val]), sorted(shuffled[n_val:])
    print(f"fonts: {len(train_fams)} training families, held out {held}")
    print(f"words: {len(train_words)} training, {len(val_words)} held out")

    total = args.epochs * args.samples_per_epoch
    train_ds = WordStyles(fonts, train_fams, train_words, total, seed=args.seed * 1000 + 1)
    kw = dict(batch_size=args.batch_size, num_workers=args.workers, worker_init_fn=_worker_init)
    if args.workers > 0:
        kw.update(prefetch_factor=4)
    train_dl = DataLoader(train_ds, shuffle=False, drop_last=True, **kw)
    val_sets = {
        "unseen fonts": WordStyles(fonts, held, val_words, args.val_samples, seed=args.seed * 1000 + 2),
        "unseen fonts, clean": WordStyles(fonts, held, val_words, args.val_samples // 2, seed=args.seed * 1000 + 3, augment=False),
        "seen fonts": WordStyles(fonts, train_fams, val_words, args.val_samples, seed=args.seed * 1000 + 4),
    }
    val_kw = dict(kw, batch_size=256)
    val_cache = {k: [b for b in DataLoader(d, **val_kw)] for k, d in val_sets.items()}  # render once

    widths = [int(v) for v in args.widths.split(",")]
    model = build_model({"widths": widths})
    n_params = sum(p.numel() for p in model.parameters())
    print(f"model: {n_params:,} parameters")
    decay = [p for n, p in model.named_parameters() if p.ndim > 1]
    no_decay = [p for n, p in model.named_parameters() if p.ndim <= 1]
    opt = torch.optim.AdamW([{"params": decay, "weight_decay": 5e-4}, {"params": no_decay, "weight_decay": 0}], lr=args.lr)
    steps = total // args.batch_size
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=args.lr, total_steps=steps, pct_start=0.15)
    loss_fn = nn.CrossEntropyLoss(label_smoothing=0.05)
    steps_per_epoch = args.samples_per_epoch // args.batch_size

    def evaluate(name):
        model.eval()
        ys, ps, fs = [], [], []
        with torch.inference_mode():
            for x, y, fam in val_cache[name]:
                ps.append(model(x).argmax(1).numpy()); ys.append(y.numpy()); fs.append(fam.numpy())
        return np.concatenate(ys), np.concatenate(ps), np.concatenate(fs)

    t_start = time.time()
    history = []
    model.train()
    run_loss, run_acc, n_seen = 0.0, 0.0, 0
    recent = deque(maxlen=40)  # training batches for BatchNorm recalibration
    for step, (x, y, _) in enumerate(train_dl, 1):
        logits = model(x)
        loss = loss_fn(logits, y)
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
        sched.step()
        run_loss += loss.item() * len(y)
        run_acc += float((logits.argmax(1) == y).sum())
        n_seen += len(y)
        recent.append(x)
        if step % steps_per_epoch == 0 or step == steps:
            ep = math.ceil(step / steps_per_epoch)
            recalibrate_bn(model, recent)
            yu, pu, _ = evaluate("unseen fonts")
            ys_, ps_, _ = evaluate("seen fonts")
            row = (ep, run_loss / n_seen, run_acc / n_seen, float((yu == pu).mean()), float((ys_ == ps_).mean()),
                   time.time() - t_start)
            history.append(row)
            print(f"epoch {ep:2d}  loss {row[1]:.3f}  train acc {row[2]:.1%}  val unseen {row[3]:.1%}  "
                  f"val seen {row[4]:.1%}  {row[5] / 60:.1f} min", flush=True)
            run_loss, run_acc, n_seen = 0.0, 0.0, 0
            model.train()
    train_time = time.time() - t_start

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    config = {"widths": widths, "dropout": 0.3, "n_classes": 4, "height": HEIGHT, "width": WIDTH,
              "classes": list(CLASSES)}
    torch.save({"state_dict": model.state_dict(), "config": config}, out)
    size_kb = out.stat().st_size / 1024
    print(f"saved {out} ({size_kb:.0f} KB)")

    sections = {}
    for name in val_sets:
        y, p, fam = evaluate(name)
        fams = held if "unseen" in name else train_fams
        sections[name] = metrics_text(y, p, f"Validation, {name}") + "\n\nPer family: " + per_family(y, p, fam, fams)
        print("\n" + sections[name])

    sample_txt = "(sample PDF not found; run `python samples/make_sample.py`)"
    if Path(args.sample_pdf).is_file():
        sample_txt = sample_pdf_check(Path(args.sample_pdf), out, args.seed)
        print("\n" + sample_txt)

    c1, c2, c3, c4 = widths
    c4x2 = 2 * c4
    hist = "\n".join(f"| {e} | {l:.3f} | {a:.1%} | {u:.1%} | {s:.1%} | {t / 60:.1f} |" for e, l, a, u, s, t in history)
    report = f"""# Word font-style CNN

Classifies a single word image as **regular / bold / italic / bold-italic**. OCR (docTR) gives words
and boxes but no font style; in our textbooks style carries meaning (bold = French phrase,
italic = English translation, regular = explanation or pronunciation guide), so this restores it for
scanned pages. Code: `backend/app/style_cnn.py` (inference), `backend/training/train_style_cnn.py`
(this report is written by the training script).

## Data (synthetic, generated on the fly)

- Fonts from `{args.fonts_dir}`: {len(fonts)} families found. Families missing a style (e.g. Garamond
  has no bold-italic) are only sampled for the styles they have.
- **Training families ({len(train_fams)})**: {", ".join(train_fams)}.
- **Held-out families, never trained on ({len(held)})**: {", ".join(held)}.
- Words: {len(words)} base words (English, French with accents/ligatures and elisions like `l’étage`,
  `n’est-ce`, and pronunciation respellings like `bohN-zhoohr`, `mah-dahm`), {len(val_words)} of them held
  out for validation. Random capitalisation, trailing punctuation, parentheses `(Hello!)`, quotes.
- Rendering: PIL, x-height 8-40 px (log-uniform), ink coverage composited on paper.
- Scan/OCR augmentations: word box either the font line box (like a PDF text layer) or the ink box
  with random slack (-0.08..0.7 x-height each side, so also slightly cut), rotation ±1.5°, grey paper
  (20%), uneven lighting, ink grey level 0-90, down+up scaling (35%), Gaussian blur (50%), Gaussian
  noise (60%), contrast/brightness/gamma (50%), Otsu binarisation (8%), JPEG q25-92 (40%), RGB crops.
- Classes are sampled uniformly. {total:,} training samples ({args.epochs} epochs x {args.samples_per_epoch:,}),
  every sample freshly rendered.

## Preprocessing (`style_cnn.preprocess`, shared by training and inference)

Grayscale -> resize to height {HEIGHT} keeping aspect -> centre-crop to width {WIDTH} if wider -> invert if
light-on-dark (median < 90) -> contrast stretch from the grey-level histogram (1st percentile = ink
1.0, 90th percentile = background 0.0) -> left-align, zero-pad (background) to width {WIDTH}.

## Architecture

One 4-way softmax (classes {", ".join(CLASSES)}); `bold`/`italic` are read off the winning class and
`confidence` is its probability.

```
input 1x32x128
conv3x3({c1})+BN+ReLU, maxpool2      -> {c1}x16x64
conv3x3({c2})+BN+ReLU, maxpool2      -> {c2}x8x32
conv3x3({c3})+BN+ReLU x2, maxpool2   -> {c3}x4x16
conv3x3({c4})+BN+ReLU x2            -> {c4}x4x16
global mean pool ++ global max pool -> {c4x2}
dropout 0.3, linear -> 4
```

- Parameters: **{n_params:,}**; weights file `backend/app/weights/style_cnn.pt` {size_kb:.0f} KB (float32 state_dict + config).
- Training: AdamW (lr {args.lr}, one-cycle, weight decay 5e-4), label smoothing 0.05, batch {args.batch_size},
  CPU ({args.threads} threads, {args.workers} data workers). **Training time: {train_time / 60:.1f} min.**
  BatchNorm running statistics are recomputed over the last 40 training batches before each
  evaluation and before saving. The final weights are used (no checkpoint selection on validation).

| epoch | loss | train acc | val unseen fonts | val seen fonts | minutes |
|---|---|---|---|---|---|
{hist}

## Results

Validation sets use held-out words. "Unseen fonts" = the held-out families, with the same random
degradations as training; "clean" = no degradations, PDF-like line box. "Seen fonts" = training
families, new samples and words.

{sections["unseen fonts"]}

{sections["unseen fonts, clean"]}

{sections["seen fonts"]}

## End-to-end check on the sample lesson

Page 1 of `samples/sample-french-lesson.pdf` rendered at 200 DPI; boxes from `page.get_text("words")`
(scaled x200/72), true style from the text-layer spans (bold = flags & 16, italic = flags & 2). The
page uses Charis SIL and Nimbus Sans Bold, which are not among the training fonts.

{sample_txt}

## Limitations

- Each word is judged alone. Bold vs regular depends on stroke width relative to letter size, which
  scanning changes (ink spread, toner, thresholding); a heavy scan of regular text can look bold.
  Callers can smooth over a line or phrase (styles rarely change mid-phrase) or compare against
  the page's typical stroke weight using `style_probs`.
- Very short tokens (`!`, `?`, `a`, `(`, `Et`, `À`) carry little evidence; expect low confidence
  there and prefer the style of neighbouring words.
- Trained on synthetic renders of Windows fonts only. Unusual display faces, semibold/light weights,
  condensed faces, small caps, underlines, coloured or highlighted text are not modelled.
- Assumes dark text on a light background and roughly horizontal words (±1.5° in training).
- Words wider than 4x their box height are centre-cropped to the model width; the style is judged on
  the middle of the word.
"""
    rp = Path(args.report)
    rp.parent.mkdir(parents=True, exist_ok=True)
    rp.write_text(report, encoding="utf-8")
    print(f"\nreport: {rp}")


if __name__ == "__main__":
    main()
