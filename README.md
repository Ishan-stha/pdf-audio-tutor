# PDF Audio Tutor

**A textbook-aware reader for language learners.** Upload the PDF of your language textbook and listen to
every line of every page. English explanations are read by an English voice and French phrases by a French
voice, switching mid-sentence. Pronunciation guides like *(bohN-zhoohr)* are skipped, and each character in a
dialogue gets their own male or female voice.

> Status: early development. Phases 0–2 (reader, player, dialogue voices) are built; computer-vision OCR is next.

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
- Flags scanned pages that need OCR (OCR itself is the next phase)

## How it works

```
PDF ──► extract characters with font + position (PyMuPDF)
    ──► group into runs by style; brackets become their own run
    ──► classify each run: language (lingua + typography prior), pronunciation guide, heading, speaker label
    ──► dialogue pass: attach lines to speakers, infer gender, carry state across pages
    ──► page script (JSON, cached) ──► browser voices (Web Speech API) + highlight boxes on the PDF
```

On *French For Dummies* (480 pages) the parser processes the whole book in about 7.5 s (16 ms per page) with no
errors. It produced about 10,500 English and 7,100 French segments, skipped 4,800 pronunciation guides, and
flagged 12 image-only pages for OCR.

## Quick start

Requirements: Python 3.12+, Node 20+.

```bash
# backend
cd backend
python -m venv .venv
.venv/Scripts/activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements-dev.txt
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
backend/   FastAPI app, PDF parser, tests
frontend/  React + TypeScript + Vite reader and player
samples/   script that builds a copyright-free sample lesson PDF
planning/  project plan page
```

## Roadmap

1. ✅ Reader, player, language tagging, pronunciation-guide skipping
2. ✅ Dialogue speakers and voices
3. ⏳ Computer vision for scanned PDFs (docTR + Tesseract, free and local)
4. ⏸ Optional AI agent for unusual layouts (bring your own API key)
5. ⏳ Neural voices (Piper, offline), audio cache, MP3 export
6. ⏳ Installable PWA, CI, live demo

## Copyright

This repository contains no textbook content. Use the app with PDFs you own. Uploaded books stay on your
machine (`backend/data/`, ignored by git). The demo uses an original sample lesson in `samples/`.

## License

MIT
