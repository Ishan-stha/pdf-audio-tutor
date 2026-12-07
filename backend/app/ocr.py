"""Computer vision: read text from page images when the PDF has no usable text layer.

Engines (free, run locally):
  doctr      docTR: a CNN detector finds words, a recogniser (CRNN or a vision transformer)
             reads them. Its pretrained vocabulary includes French accents. Default when installed.
  tesseract  Tesseract 5 (LSTM), lighter. Used when docTR is missing and the tesseract binary exists.

Choose with the env var PDF_AUDIO_OCR = doctr | tesseract | off,
and the docTR models with PDF_AUDIO_OCR_PRESET = fast | balanced (default) | transformer.

OCR output is turned into the same per-character structure the text-layer parser uses
(each character gets its word's box), so the rest of the pipeline is shared.
"""
from __future__ import annotations

import os
import shutil
import threading
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import pymupdf

from .pdflock import PDF

DPI = 200
MAX_PIXELS = 20_000_000  # a huge page is rendered coarser, not at gigabytes (A4 at 200 DPI is 3.9 million)
MAX_IMAGES = 8  # pictures read on one page
MIN_WORD_CONF = 0.3
STYLE_MIN_CONF = 0.7  # below this the style CNN's guess for a word is overridden by its neighbours


@dataclass
class Word:
    text: str
    bbox: tuple[float, float, float, float]  # PDF points
    conf: float
    bold: bool = False
    italic: bool = False


Line = list[Word]
Block = list[Line]
_lock = threading.Lock()


def _dpi(area: pymupdf.Rect) -> int:
    pixels = area.width * area.height * (DPI / 72) ** 2
    return DPI if pixels <= MAX_PIXELS else max(1, int(DPI * (MAX_PIXELS / pixels) ** 0.5))


def _render(page: pymupdf.Page, clip: pymupdf.Rect | None = None) -> np.ndarray:
    pix = page.get_pixmap(dpi=_dpi(clip or page.rect), clip=clip, colorspace=pymupdf.csRGB, alpha=False)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3).copy()


# Detector + recogniser pairs, measured on the sample lesson on a 16-thread CPU
# (scripts/ocr_benchmark.py --all-presets). All read French accents correctly.
PRESETS = {
    "fast": ("db_mobilenet_v3_large", "crnn_mobilenet_v3_large"),  # ~1.3 s/page, CER ~1.0%
    "balanced": ("db_resnet50", "crnn_vgg16_bn"),                  # ~3.9 s/page, CER ~0.7%  (default)
    "transformer": ("fast_base", "vitstr_small"),                  # ~4.9 s/page, CER ~0.4-1.5%  (ViT recogniser)
}


class DoctrEngine:
    name = "doctr"

    def __init__(self, preset: str | None = None) -> None:
        from doctr.models import ocr_predictor

        self.preset = (preset or os.environ.get("PDF_AUDIO_OCR_PRESET", "balanced")).lower()
        if self.preset not in PRESETS:
            raise ValueError(f"Unknown OCR preset {self.preset!r}; choose from {', '.join(PRESETS)}")
        det, reco = PRESETS[self.preset]
        # CNN text detection (DBNet / FAST) + text recognition (CRNN or a vision transformer)
        self.model = ocr_predictor(det_arch=det, reco_arch=reco, pretrained=True, assume_straight_pages=True)
        self.name = f"doctr/{self.preset} ({det} + {reco})"

    def read(self, image: np.ndarray, area: pymupdf.Rect) -> list[Block]:
        doc = self.model([image])
        blocks: list[Block] = []
        for b in doc.pages[0].blocks:
            lines: list[Line] = []
            for ln in b.lines:
                words = []
                for w in ln.words:
                    (x0, y0), (x1, y1) = w.geometry
                    words.append(Word(w.value, (area.x0 + x0 * area.width, area.y0 + y0 * area.height,
                                                area.x0 + x1 * area.width, area.y0 + y1 * area.height), float(w.confidence)))
                if words:
                    lines.append(words)
            if lines:
                blocks.append(lines)
        return blocks


class TesseractEngine:
    name = "tesseract"

    def __init__(self, langs: str = "eng+fra") -> None:
        import pytesseract  # type: ignore[import-not-found]

        self.tess = pytesseract
        self.langs = langs

    def read(self, image: np.ndarray, area: pymupdf.Rect) -> list[Block]:
        d = self.tess.image_to_data(image, lang=self.langs, output_type=self.tess.Output.DICT)
        sx, sy = area.width / image.shape[1], area.height / image.shape[0]
        groups: dict[tuple[int, int], dict[int, Line]] = {}
        for i, text in enumerate(d["text"]):
            if not text.strip() or float(d["conf"][i]) < 0:
                continue
            x, y, w, h = d["left"][i], d["top"][i], d["width"][i], d["height"][i]
            word = Word(text, (area.x0 + x * sx, area.y0 + y * sy, area.x0 + (x + w) * sx, area.y0 + (y + h) * sy),
                        float(d["conf"][i]) / 100)
            groups.setdefault((d["block_num"][i], d["par_num"][i]), {}).setdefault(d["line_num"][i], []).append(word)
        return [list(lines.values()) for lines in groups.values()]


@lru_cache(maxsize=1)
def engine():
    """The OCR engine to use, or None when OCR is off or nothing is installed."""
    choice = os.environ.get("PDF_AUDIO_OCR", "auto").lower()
    if choice == "off":
        return None
    if choice in ("auto", "doctr"):
        try:
            return DoctrEngine()
        except ImportError:
            if choice == "doctr":
                raise
    if choice in ("auto", "tesseract") and shutil.which("tesseract"):
        try:
            return TesseractEngine()
        except ImportError:
            pass
    return None


def read_page(page: pymupdf.Page, clip: pymupdf.Rect | None = None) -> list[Block]:
    """OCR a whole page (or the `clip` area of it). Returns blocks of lines of words in PDF points."""
    eng = engine()
    if eng is None:
        return []
    area = clip or page.rect
    image = _render(page, clip)
    with PDF.released():  # the models do not need PyMuPDF, so let other pages be parsed meanwhile
        with _lock:  # the models are not re-entrant
            blocks = eng.read(image, area)
        blocks = [[[w for w in ln if w.conf >= MIN_WORD_CONF] for ln in b] for b in blocks]
        _add_styles(blocks, image, area)
    return blocks


def _add_styles(blocks: list[Block], image: np.ndarray, area: pymupdf.Rect) -> None:
    """Put bold/italic back on OCR words with our font-style CNN (app/style_cnn.py).

    Each word is judged on its own, which is unreliable for tiny tokens ("!", "À"), so a word
    that is short or uncertain takes the style of its neighbours on the same line.
    """
    if os.environ.get("PDF_AUDIO_STYLE_CNN", "on").lower() == "off":
        return
    from . import style_cnn

    if not style_cnn.available():
        return
    words = [w for b in blocks for ln in b for w in ln]
    if not words:
        return
    k = _dpi(area) / 72
    boxes = [(round((w.bbox[0] - area.x0) * k), round((w.bbox[1] - area.y0) * k),
              round((w.bbox[2] - area.x0) * k), round((w.bbox[3] - area.y0) * k)) for w in words]
    for w, (bold, italic, conf) in zip(words, style_cnn.classify_words(image, boxes)):
        w.bold, w.italic, w.conf_style = bold, italic, conf
    for b in blocks:
        for ln in b:
            _smooth_line(ln)


def _smooth_line(line: Line) -> None:
    def weak(w: Word) -> bool:
        return sum(c.isalnum() for c in w.text) < 3 or getattr(w, "conf_style", 1.0) < STYLE_MIN_CONF

    for i, w in enumerate(line):
        if not weak(w):
            continue
        left = next((x for x in reversed(line[:i]) if not weak(x)), None)
        right = next((x for x in line[i + 1:] if not weak(x)), None)
        # Prefer the side that agrees with the other; otherwise the word it is attached to
        # (punctuation belongs to the word before it, a short word like "À" to the word after).
        if left and right and (left.bold, left.italic) == (right.bold, right.italic):
            src = left
        elif not any(c.isalnum() for c in w.text):
            src = left or right
        else:
            src = right or left
        if src:
            w.bold, w.italic = src.bold, src.italic


def text_images(page: pymupdf.Page, min_share: float = 0.15) -> list[pymupdf.Rect]:
    """Large pictures on a page that has text: they may hold text of their own (charts, scanned inserts)."""
    page_area = page.rect.width * page.rect.height
    out = []
    for info in page.get_image_info():
        r = pymupdf.Rect(info["bbox"]) & page.rect
        if r.is_empty or r.width * r.height < page_area * min_share:
            continue
        out.append(r)
        if len(out) == MAX_IMAGES:
            break
    return out
