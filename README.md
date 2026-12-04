# PDF Audio Tutor

**A textbook-aware reader for language learners.** Upload the PDF of your language textbook and listen to
every line of every page. English explanations are read by an English voice and French phrases by a French
voice, switching mid-sentence. Pronunciation guides like *(bohN-zhoohr)* are skipped, and each character in a
dialogue gets their own male or female voice.

> Status: early development. Phases 0–3 are built: reader, player, dialogue voices, and computer vision for scanned PDFs.

## Why

Language textbooks are written to be read, but pronunciation has to be heard. General "read aloud" tools
read the French with an English voice (or the reverse), read the phonetic respellings aloud, and give every
character in a conversation the same voice. This app understands how a textbook is laid out.

## What it does

- Reads **every line of every page**, in order, with a voice that matches each piece's language
- Uses the book's **typography**: bold means target language, italic means translation, and plain text in
  brackets after a French phrase is a pronunciation guide, which gets skipped
- **Dialogues**: finds speaker labels ("Marc:"), works out each speaker's gender from names, titles
  ("Madame Rivet"), context ("his wife Christine") and French agreement ("Enchant**ée**"), and keeps a
  voice per character, even across page breaks
- **Player**: play/pause, previous/next line, previous/next page, jump to page, 0.5×–2× speed, repeat line,
  click any line on the page to start there, live highlight on the PDF
- **Reading modes**: everything, French only, English only
- **Scanned PDFs**: pages with no text layer are read with computer vision (OCR), and a small CNN trained for
  this project puts bold and italic back, so the typography rules work on scans too

## How it works

```
PDF ──► extract characters with font + position (PyMuPDF)
        (no text layer? ──► OCR: docTR CNN detector + recogniser ──► style CNN restores bold/italic)
    ──► group into runs by style; brackets become their own run
    ──► classify each run: language (lingua + typography prior), pronunciation guide, heading, speaker label
    ──► dialogue pass: attach lines to speakers, infer gender, carry state across pages
    ──► page script (JSON, cached) ──► browser voices (Web Speech API) + highlight boxes on the PDF
```

On *French For Dummies* (480 pages) the parser processes the whole book in about 7.5 s (16 ms per page) with no
errors. It produced about 10,500 English and 7,100 French segments, skipped 4,800 pronunciation guides, and
found 12 image-only pages, which go to OCR.

### Computer vision for scanned pages

- **OCR** with [docTR](https://github.com/mindee/doctr): a CNN finds the words, a recogniser reads them, French
  accents included. Three presets (`PDF_AUDIO_OCR_PRESET` = `fast` ~1.3 s/page, `balanced` ~4 s/page (default),
  `transformer` ~5 s/page on a laptop CPU), Tesseract as a fallback. On clean and noisy scans of the sample lesson
  the character error rate is 0.4–1.5% ([benchmark](docs/ocr-benchmark.md)).
- **Font-style CNN** (`backend/app/style_cnn.py`): OCR loses bold and italic, which this app relies on to tell
  French from translations. A 165k-parameter CNN, trained from scratch on synthetic word images
  (22 fonts, accented French, blur/noise/JPEG augmentations), classifies each word as regular, bold, italic or
  bold italic: 98.1% accuracy on fonts it never saw and 131/132 words on the scanned sample page, at about
  0.2 s per page ([report](docs/style-cnn.md), [training script](backend/training/train_style_cnn.py)).
- With both, the scanned sample page gives the same script as the original: speakers, genders, languages,
  headings and skipped pronunciation guides.

## Quick start

Requirements: Python 3.12+, Node 20+.

```bash
# backend
cd backend
python -m venv .venv
.venv/Scripts/activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements-dev.txt
pip install -r requirements-ocr.txt   # optional: OCR for scanned PDFs (PyTorch, a few hundred MB)
uvicorn app.main:app --reload     # http://127.0.0.1:8000

# frontend (second terminal)
cd frontend
npm install
npm run dev                       # http://localhost:5173
```

Open the app and click **Try the sample lesson**, or upload your own PDF.
For the best free voices on Windows, use Microsoft Edge, which has natural French and English voices.

Tests: `cd backend && pytest`
Inspect what the parser sees on a page: `python scripts/dump_page.py <file.pdf> <page>`

## Project layout

```
backend/   FastAPI app, PDF parser, OCR + style CNN, tests, training script
docs/      OCR benchmark and style-CNN report
frontend/  React + TypeScript + Vite reader and player
samples/   script that builds a copyright-free sample lesson PDF
```

## Roadmap

1. ✅ Reader, player, language tagging, pronunciation-guide skipping
2. ✅ Dialogue speakers and voices
3. ✅ Computer vision for scanned PDFs (docTR OCR + our own font-style CNN, free and local)
4. ⏸ Optional AI agent for unusual layouts (bring your own API key)
5. ⏳ Neural voices (Piper, offline), audio cache, MP3 export
6. ⏳ Installable PWA, live demo (CI ✅)

## Copyright

This repository contains no textbook content. Use the app with PDFs you own. Uploaded books stay on your
machine (`backend/data/`, ignored by git). The demo uses an original sample lesson in `samples/`.

## License

MIT
