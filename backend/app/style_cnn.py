"""Font style of a word image (regular / bold / italic / bold-italic) with a small CNN.

Why: in language textbooks the font says what a phrase is (bold = French, italic = English
translation, regular = explanation or pronunciation guide). PDF text layers keep that, but OCR
(docTR) only gives words and boxes. This module looks at each word crop and restores the style.

The model is trained on synthetic word renders (Windows fonts plus scan-like degradations) by
``backend/training/train_style_cnn.py``; see ``docs/style-cnn.md`` for data, accuracy and limits.

Public API
    available() -> bool
    classify_crops(crops) -> list[(bold, italic, confidence)]
    classify_words(image, boxes_px) -> list[(bold, italic, confidence)]
    style_probs(crops) -> np.ndarray (N, 4) class probabilities, order CLASSES

torch is imported lazily, so importing this module is cheap and safe without torch installed.
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Sequence

import numpy as np

WEIGHTS = Path(__file__).resolve().parent / "weights" / "style_cnn.pt"
HEIGHT, WIDTH = 32, 128
# Class index -> (bold, italic). One 4-way softmax; confidence is the top class probability.
CLASSES = ("regular", "bold", "italic", "bold_italic")
CLASS_STYLE = ((False, False), (True, False), (False, True), (True, True))
BATCH = 64

_lock = threading.Lock()
_model: Any = None
_config: dict | None = None


# ---------------------------------------------------------------- preprocessing (shared with training)
def _to_gray(crop: np.ndarray) -> np.ndarray:
    import cv2

    a = np.asarray(crop)
    if a.dtype != np.uint8:
        a = np.clip(a, 0, 255).astype(np.uint8)
    if a.ndim == 3:
        if a.shape[2] == 4:
            a = cv2.cvtColor(a, cv2.COLOR_RGBA2GRAY)
        elif a.shape[2] == 3:
            a = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
        else:
            a = a[:, :, 0]
    return a


def preprocess(crop: np.ndarray, height: int = HEIGHT, width: int = WIDTH) -> np.ndarray:
    """One word crop (uint8 gray or RGB/RGBA) -> float32 (height, width), ink = 1, background = 0.

    Grayscale, resize to `height` keeping the aspect ratio, contrast-stretch so the background is 0
    and the darkest ink is 1, then left-align and zero-pad (background) or centre-crop to `width`.
    Training and inference both use this function, so they always agree.
    """
    import cv2

    g = _to_gray(crop)
    out = np.zeros((height, width), np.float32)
    if g.size == 0 or g.shape[0] < 2 or g.shape[1] < 2:
        return out
    h, w = g.shape
    nw = max(1, int(round(w * height / h)))
    interp = cv2.INTER_AREA if h > height else cv2.INTER_LINEAR
    g = cv2.resize(g, (nw, height), interpolation=interp)
    if nw > width:  # keep the middle of long words
        x0 = (nw - width) // 2
        g = g[:, x0:x0 + width]
    # grey-level quantiles from the histogram (fast, uint8): median, 1st and 90th percentile
    hist = np.bincount(g.ravel(), minlength=256)
    if np.searchsorted(hist.cumsum(), 0.5 * g.size) < 90:  # light text on a dark background: flip
        hist, g = hist[::-1], 255 - g
    cdf = hist.cumsum()
    lo, hi = float(np.searchsorted(cdf, 0.01 * g.size)), float(np.searchsorted(cdf, 0.90 * g.size))
    if hi - lo < 25:  # nearly blank crop: no stretch, just invert
        lut = (255.0 - np.arange(256, dtype=np.float32)) / 255.0
    else:
        lut = np.clip((hi - np.arange(256, dtype=np.float32)) / (hi - lo), 0.0, 1.0)
    out[:, :g.shape[1]] = lut[g]
    return out


# ---------------------------------------------------------------- model
def build_model(config: dict | None = None):
    """The CNN, built from a small config dict (stored next to the weights)."""
    import torch
    from torch import nn

    cfg = {"widths": [16, 32, 48, 96], "dropout": 0.3, "n_classes": len(CLASSES)}
    cfg.update(config or {})
    c1, c2, c3, c4 = cfg["widths"]

    def conv(cin: int, cout: int) -> list[nn.Module]:
        return [nn.Conv2d(cin, cout, 3, padding=1, bias=False), nn.BatchNorm2d(cout), nn.ReLU(inplace=True)]

    class StyleCNN(nn.Module):
        # 6 conv layers; with the default widths ~165k parameters and ~22M multiply-adds per word
        def __init__(self) -> None:
            super().__init__()
            self.features = nn.Sequential(
                *conv(1, c1), nn.MaxPool2d(2),                   # 1x32x128 -> 16x16x64 (stroke detail at full res)
                *conv(c1, c2), nn.MaxPool2d(2),                  # -> 32x8x32
                *conv(c2, c3), *conv(c3, c3), nn.MaxPool2d(2),   # -> 64x4x16
                *conv(c3, c4), *conv(c4, c4),                    # -> 128x4x16
            )
            self.head = nn.Sequential(nn.Dropout(cfg["dropout"]), nn.Linear(2 * c4, cfg["n_classes"]))

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            f = self.features(x)
            # mean + max pooling over the whole word: independent of word length and padding
            return self.head(torch.cat([f.mean(dim=(2, 3)), f.amax(dim=(2, 3))], dim=1))

    return StyleCNN()


def available() -> bool:
    """True when torch is importable and the trained weights file exists."""
    if not WEIGHTS.is_file():
        return False
    try:
        import torch  # noqa: F401
    except Exception:
        return False
    return True


def _load():
    global _model, _config
    if _model is not None:
        return _model
    with _lock:
        if _model is None:
            import torch

            ckpt = torch.load(WEIGHTS, map_location="cpu", weights_only=True)
            model = build_model(ckpt.get("config"))
            model.load_state_dict(ckpt["state_dict"])
            model.eval()
            _config = dict(ckpt.get("config") or {})
            _model = _for_inference(model)
    return _model


def _for_inference(model):
    """Fold each BatchNorm into its conv and use channels-last memory (2-4x faster on CPU, same outputs)."""
    import torch
    from torch import nn
    from torch.nn.utils.fusion import fuse_conv_bn_eval

    layers = list(model.features)
    for i in range(len(layers) - 1):
        if isinstance(layers[i], nn.Conv2d) and isinstance(layers[i + 1], nn.BatchNorm2d):
            layers[i], layers[i + 1] = fuse_conv_bn_eval(layers[i], layers[i + 1]), nn.Identity()
    model.features = nn.Sequential(*layers)
    return model.to(memory_format=torch.channels_last).eval()


# ---------------------------------------------------------------- inference
def style_probs(crops: Sequence[np.ndarray]) -> np.ndarray:
    """Class probabilities (N, 4) in CLASSES order for word crops."""
    if len(crops) == 0:
        return np.zeros((0, len(CLASSES)), np.float32)
    import torch

    model = _load()
    h = int((_config or {}).get("height", HEIGHT))
    w = int((_config or {}).get("width", WIDTH))
    x = np.stack([preprocess(c, h, w) for c in crops])[:, None]
    out = []
    with torch.inference_mode():
        for i in range(0, len(x), BATCH):
            logits = model(torch.from_numpy(x[i:i + BATCH]).contiguous(memory_format=torch.channels_last))
            out.append(torch.softmax(logits.float(), dim=1).numpy())
    return np.concatenate(out)


def _to_styles(probs: np.ndarray) -> list[tuple[bool, bool, float]]:
    idx = probs.argmax(axis=1)
    return [(CLASS_STYLE[k][0], CLASS_STYLE[k][1], float(probs[i, k])) for i, k in enumerate(idx)]


def classify_crops(crops: list[np.ndarray]) -> list[tuple[bool, bool, float]]:
    """(bold, italic, confidence) for each single-word crop (uint8 grayscale or RGB)."""
    return _to_styles(style_probs(crops))


def classify_words(image: np.ndarray, boxes_px: list[tuple[int, int, int, int]]) -> list[tuple[bool, bool, float]]:
    """Crop each (x0, y0, x1, y1) pixel box from a page image (RGB uint8, e.g. 200 DPI) and classify.

    Boxes are clipped to the image. A box with no area gives (False, False, 0.0).
    """
    if not boxes_px:
        return []
    gray = _to_gray(image)
    H, W = gray.shape[:2]
    crops, keep = [], []
    for i, (x0, y0, x1, y1) in enumerate(boxes_px):
        x0, x1 = max(0, int(round(x0))), min(W, int(round(x1)))
        y0, y1 = max(0, int(round(y0))), min(H, int(round(y1)))
        if x1 - x0 >= 2 and y1 - y0 >= 2:
            crops.append(gray[y0:y1, x0:x1])
            keep.append(i)
    result: list[tuple[bool, bool, float]] = [(False, False, 0.0)] * len(boxes_px)
    for i, style in zip(keep, classify_crops(crops)):
        result[i] = style
    return result
