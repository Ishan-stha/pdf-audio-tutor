"""Word font-style CNN (app/style_cnn.py): clean renders of held-out fonts and a page-sized image.

Skipped when torch or the trained weights are missing. The fonts used here (Georgia, Verdana) were
held out of training, so these checks exercise generalisation to unseen fonts.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("torch")
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from app import style_cnn  # noqa: E402

if not style_cnn.available():
    pytest.skip("style CNN weights missing (run backend/training/train_style_cnn.py)", allow_module_level=True)

FONTS = Path("C:/Windows/Fonts")
HELD_OUT = {
    "georgia": ["georgia.ttf", "georgiab.ttf", "georgiai.ttf", "georgiaz.ttf"],
    "verdana": ["verdana.ttf", "verdanab.ttf", "verdanai.ttf", "verdanaz.ttf"],
}
STYLES = [(False, False), (True, False), (False, True), (True, True)]
WORDS = ["Bonjour", "l’étage", "bohN-zhoohr", "evening"]


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    path = FONTS / name
    if not path.is_file():
        pytest.skip(f"font {path} not available")
    return ImageFont.truetype(str(path), size)


def render(text: str, f: ImageFont.FreeTypeFont, pad: int = 6) -> np.ndarray:
    l, t, r, b = f.getbbox(text)
    img = Image.new("RGB", (r - l + 2 * pad, b - t + 2 * pad), "white")
    ImageDraw.Draw(img).text((pad - l, pad - t), text, font=f, fill="black")
    return np.asarray(img)


def test_preprocess_shape_and_range():
    x = style_cnn.preprocess(render("Bonjour", font("georgia.ttf", 40)))
    assert x.shape == (style_cnn.HEIGHT, style_cnn.WIDTH) and x.dtype == np.float32
    assert 0.0 <= x.min() and x.max() <= 1.0 and x.max() > 0.5
    assert style_cnn.preprocess(np.zeros((0, 0), np.uint8)).shape == (style_cnn.HEIGHT, style_cnn.WIDTH)


@pytest.mark.parametrize("family", sorted(HELD_OUT))
def test_held_out_font_styles(family):
    files = HELD_OUT[family]
    crops, truth = [], []
    for style, name in zip(STYLES, files):
        f = font(name, 40)  # x-height about 20 px, like 12 pt body text at 200 DPI
        for w in WORDS:
            crops.append(render(w, f))
            truth.append(style)
    res = style_cnn.classify_crops(crops)
    assert len(res) == len(crops)
    assert all(isinstance(b, bool) and isinstance(i, bool) and 0.0 <= c <= 1.0 for b, i, c in res)
    styles_ok = 0
    for k, style in enumerate(STYLES):
        got = [(b, i) for b, i, _ in res[k * len(WORDS):(k + 1) * len(WORDS)]]
        if sum(g == style for g in got) > len(WORDS) // 2:
            styles_ok += 1
    word_acc = np.mean([(b, i) == t for (b, i, _), t in zip(res, truth)])
    assert styles_ok >= 3, (family, res)
    assert word_acc >= 0.75, (family, word_acc)


def test_classify_words_on_page_image():
    page = Image.new("RGB", (1700, 2200), "white")  # US letter at 200 DPI
    draw = ImageDraw.Draw(page)
    boxes, truth = [], []
    x, y = 120, 150
    for style, name in zip(STYLES, HELD_OUT["georgia"]):
        f = font(name, 33)  # 12 pt at 200 DPI
        for w in WORDS:
            l, t, r, b = draw.textbbox((x, y), w, font=f)
            draw.text((x, y), w, font=f, fill="black")
            boxes.append((l - 4, t - 5, r + 4, b + 5))
            truth.append(style)
            x = r + 30
        x, y = 120, y + 70
    boxes.append((10, 10, 10, 40))           # empty box
    boxes.append((1650, 2150, 1800, 2300))   # runs off the page
    res = style_cnn.classify_words(np.asarray(page), boxes)
    assert len(res) == len(boxes)
    assert res[-2] == (False, False, 0.0)
    acc = np.mean([(b, i) == t for (b, i, _), t in zip(res, truth)])
    assert acc >= 0.75, res
    assert style_cnn.classify_words(np.asarray(page), []) == []
