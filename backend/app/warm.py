"""Prepare a public demo while its container is built:  python -m app.warm

Downloads the voices and OCR models, then reads the sample lesson once and keeps its page scripts,
pronunciation and audio, so the sample starts at once and costs the server nothing however many people try it.
"""
from __future__ import annotations

import shutil

from . import export, ocr, pronounce, store, tts
from .main import SAMPLE

# The defaults (Pierre's model includes Jessica), and Gilles, the earlier default, for those who chose him.
VOICES = [v.id for v in tts.VOICES.values() if v.default] + ["fr_FR-gilles-low"]


def main() -> None:
    tts.require_engine()
    for voice_id in VOICES:
        voice = tts.VOICES[voice_id]
        tts.install(voice_id)
        st = tts._installs.get(voice.model.name)
        if st and st.thread:
            st.thread.join()
        if not tts.is_installed(voice):
            raise SystemExit(f"Could not download {voice_id}: {st.error if st else '?'}")
        print("voice", voice_id, flush=True)

    eng = ocr.engine()
    if eng is None:
        raise SystemExit("No OCR engine is installed.")
    print("ocr", eng.name, flush=True)

    shelf = store.sample_dir()
    shutil.rmtree(shelf, ignore_errors=True)
    book = store.add_book(SAMPLE.read_bytes(), SAMPLE.name, books=shelf)
    opts = export.ExportOptions(first_page=1, last_page=book.pages)
    lines = 0
    for n in range(book.pages):
        script = store.get_page(book.id, n, shelf)
        if not script.segments:
            raise SystemExit(f"Nothing was read on page {n + 1} of the sample.")
        pronounce.page_guides(book.id, n, "ne", shelf)
        for voice_id, text in export.page_lines(script, book, opts)[0]:
            tts.synthesize(voice_id, text)
            lines += 1
    tts.shutdown()
    tts.pin_cache()
    print(f"sample: {book.pages} pages, {lines} lines", flush=True)


if __name__ == "__main__":
    main()
