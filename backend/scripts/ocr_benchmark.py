"""OCR accuracy on our own sample lesson, where the true text is known.

Each text page of the sample is turned into an image ("scanned") at two quality levels:
  clean  200 DPI render, as from a good flatbed scanner
  noisy  150 DPI, slight blur, 0.7° tilt and speckle noise, as from a phone photo or old scan
then read back with OCR and compared with the PDF's real text.

Metrics
  CER            character error rate (edit distance / length), lower is better
  word recall    share of the true words OCR found (order ignored)
  accent recall  the same, only for words with French accents (é, è, à, ç, ...)

Usage (from backend/):  python scripts/ocr_benchmark.py [--out ../docs/ocr-benchmark.md]
"""
from __future__ import annotations

import argparse
import io
import re
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "samples"))
sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]

import numpy as np  # noqa: E402
import pymupdf  # noqa: E402
from PIL import Image, ImageFilter  # noqa: E402

from app import ocr  # noqa: E402
from make_sample import build  # noqa: E402

ACCENTS = re.compile(r"[éèêëàâçùûôîïœ]", re.I)


def norm(s: str) -> str:
    s = s.replace("’", "'").replace("“", '"').replace("”", '"')
    return " ".join(s.split())


def words(s: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:['-][^\W_]+)*", norm(s).lower())


def edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def scanned_page(page: pymupdf.Page, quality: str) -> pymupdf.Document:
    dpi = 200 if quality == "clean" else 150
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    if quality == "noisy":
        img = img.filter(ImageFilter.GaussianBlur(0.8)).rotate(0.7, fillcolor=255, resample=Image.BICUBIC)
        arr = np.asarray(img).astype(np.int16)
        rng = np.random.default_rng(7)
        arr = arr + rng.normal(0, 18, arr.shape).astype(np.int16)
        arr[rng.random(arr.shape) < 0.002] = 0  # specks
        img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    doc = pymupdf.open()
    p = doc.new_page(width=page.rect.width, height=page.rect.height)
    p.insert_image(p.rect, stream=buf.getvalue())
    return doc


def ocr_text(eng, page: pymupdf.Page) -> str:
    blocks = eng.read(ocr._render(page), page.rect)
    return "\n".join(" ".join(w.text for w in ln) for b in blocks for ln in b)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path)
    ap.add_argument("--all-presets", action="store_true", help="compare every docTR preset")
    args = ap.parse_args()

    try:
        presets = list(ocr.PRESETS) if args.all_presets else [None]
        engines = [ocr.DoctrEngine(p) for p in presets]
    except ImportError:
        sys.exit("docTR is not installed (pip install -r requirements-ocr.txt).")
    src = pymupdf.open(build(Path(tempfile.mkdtemp()) / "sample.pdf"))
    scans = {(q, i): scanned_page(src[i], q) for q in ("clean", "noisy") for i in (0, 1)}
    rows = []
    for eng in engines:
        ocr_text(eng, scans[("clean", 0)][0])  # warm-up, so timings exclude model start-up
        for quality in ("clean", "noisy"):
            rows.append((eng.name, quality) + score(eng, src, scans, quality))

    lines = [
        "| OCR models | Scan quality | CER (lower is better) | Word recall | Accented-word recall | Seconds / page |",
        "|---|---|---:|---:|---:|---:|",
    ]
    lines += [f"| {n} | {q} | {c:.1%} | {w:.1%} | {a:.1%} | {s:.1f} |" for n, q, c, w, a, s in rows]
    lines += ["", "Measured on the 2 text pages of `samples/sample-french-lesson.pdf` (English + French + "
              "pronunciation guides), CPU only. CER includes reading-order differences."]
    report = "\n".join(lines)
    print(report)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text("# OCR benchmark\n\n" + report + "\n\nRegenerate: `cd backend && python scripts/ocr_benchmark.py "
                            "--all-presets --out ../docs/ocr-benchmark.md`\n", "utf-8")


def score(eng, src, scans, quality):
    tot = Counter()
    for i in (0, 1):
        truth = src[i].get_text()
        t0 = time.perf_counter()
        got = ocr_text(eng, scans[(quality, i)][0])
        tot["secs"] += time.perf_counter() - t0
        a, b = norm(truth), norm(got)
        tot["edits"] += edit_distance(a, b)
        tot["chars"] += len(a)
        tw, gw = Counter(words(truth)), Counter(words(got))
        tot["words"] += sum(tw.values())
        tot["found"] += sum((tw & gw).values())
        ta = Counter({w: n for w, n in tw.items() if ACCENTS.search(w)})
        tot["acc"] += sum(ta.values())
        tot["acc_found"] += sum((ta & gw).values())
    return (tot["edits"] / tot["chars"], tot["found"] / tot["words"], tot["acc_found"] / tot["acc"], tot["secs"] / 2)


if __name__ == "__main__":
    main()
