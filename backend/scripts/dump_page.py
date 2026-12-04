"""Print the page script the parser builds, for checking the parser by eye.

Usage:  python scripts/dump_page.py <file.pdf> <page> [<page> ...]   (pages are 1-based)
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]

import pymupdf  # noqa: E402

from app.parse import Carry, document_body_size, parse_page  # noqa: E402

TAG = {"text": "", "heading": "H ", "phonetic": "~skip~ ", "speaker": "@"}


def main() -> None:
    doc = pymupdf.open(sys.argv[1])
    body = document_body_size(doc)
    for p in (int(a) - 1 for a in sys.argv[2:]):
        carry = parse_page(doc, p - 1, body_size=body)[1] if p > 0 else Carry()
        script, _ = parse_page(doc, p, carry, body_size=body)
        print(f"===== page {p + 1}  source={script.source} needs_ocr={script.needs_ocr}")
        for s in script.speakers:
            print(f"  speaker {s.name}: {s.gender} ({s.reason})")
        for s in script.segments:
            who = f" [{s.speaker}/{s.gender}]" if s.speaker and s.kind != "speaker" else ""
            print(f"  {s.lang} {TAG[s.kind]}{s.text[:110]}{who}")


if __name__ == "__main__":
    main()
