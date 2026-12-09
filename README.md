# PDF Audio Tutor

**A textbook-aware reader for language learners.** Upload the PDF of your language textbook and listen to
every line of every page. English explanations are read by an English voice and French phrases by a French
voice, switching mid-sentence. Pronunciation guides like *(bohN-zhoohr)* are skipped, and each character in a
dialogue gets their own male or female voice.

**[Try the live demo](https://ishan57-pdf-audio-tutor.hf.space)** (no account needed): press *Try the sample lesson*, or
upload a PDF of your own. It runs on a small free server, so it can take a minute to wake up.

> Status: early development. Everything that is free is built: reader, player, dialogue voices, shadowing,
> computer vision for scanned PDFs, offline neural voices with MP3 export, an installable app and a live demo.
> Next: an optional AI agent for unusual layouts.

## Why

Language textbooks are written to be read, but pronunciation has to be heard. General "read aloud" tools
read the French with an English voice (or the reverse), read the phonetic respellings aloud, and give every
character in a conversation the same voice. This app understands how a textbook is laid out.

## What it does

- Reads **every line of every page**, in order, with a voice that matches each piece's language
- Uses the book's **typography**: bold means target language, italic means translation, and plain text in
  brackets after a French phrase is a pronunciation guide, which gets skipped. Short guides printed without
  brackets under a bold phrase (*poohr suh swahr.*) are recognised by their spelling and skipped too
- **Dialogues**: finds speaker labels ("Marc:", and roles like "La serveuse:"), works out each speaker's gender from names
  and short forms ("Mike"), titles ("Madame Rivet"), roles ("L’employ**ée**"), context ("his wife Christine", "Robin waits
  at the station. *She* …") and French agreement ("Enchant**ée**"), and keeps a voice per character, even across page breaks.
  A short line of story between two turns, set in larger type than the dialogue, ends the turn. A character whose
  gender stays unknown gets a voice unlike the narrator's. A **Speakers** panel shows each guess and why, and lets you
  correct it for the whole book
- **Player**: play/pause, previous/next line, previous/next page, jump to page, 0.5×–2× speed, repeat line,
  click any line on the page to start there, live highlight on the PDF
- **Reading modes**: everything, French only, English only
- **Shadowing**: hear each French line once, twice or three times, with a pause after each play to say it back
- **Phrase cards**: the script panel shows a French phrase, its pronunciation and its meaning together in one card
- **Pronunciation in Nepali** (beta, needs Piper): the script panel can write guides like *(bohN-zhoohr)* as बोँझुर. Turn it
  on under **Pronunciation guides** in the voice settings
- **Neural voices** (optional): natural Piper voices that run on your computer, a male and a female voice per
  language, with the next lines prepared while one plays
- **MP3 export**: save a range of pages as one MP3, read the way the player reads them
- **Scanned PDFs**: pages with no text layer are read with computer vision (OCR), and a small CNN trained for
  this project puts bold and italic back, so the typography rules work on scans too
- **Installable**: add it to your desktop or phone home screen like an app (PWA)

## How it works

```
PDF ──► extract characters with font + position (PyMuPDF)
        (no text layer? ──► OCR: docTR CNN detector + recogniser ──► style CNN restores bold/italic)
    ──► group into runs by style; brackets become their own run
    ──► classify each run: language (lingua + typography prior), pronunciation guide, heading, speaker label
    ──► dialogue pass: attach lines to speakers, infer gender, carry state across pages
    ──► page script (JSON, cached) ──► browser voices (Web Speech API) + highlight boxes on the PDF
```

```mermaid
flowchart LR
    subgraph Browser["Browser (React + TypeScript)"]
        UI["Reader: PDF view (pdf.js),<br/>script panel, speakers panel"]
        Player["Player engine<br/>queue · shadowing · preload"]
        WS["Browser voices<br/>(Web Speech API)"]
        UI <--> Player
        Player --> WS
    end
    subgraph Server["Local server (FastAPI)"]
        API["REST API"]
        Parser["Page parser<br/>PyMuPDF · lingua · rules"]
        OCR["OCR<br/>docTR + style CNN"]
        TTS["Neural voices<br/>Piper (separate process)"]
        Cache[("Page scripts<br/>audio cache")]
        API --> Parser
        Parser -- "no text layer" --> OCR
        API --> TTS
        Parser --> Cache
        TTS --> Cache
    end
    Player -- "page scripts" --> API
    Player -- "audio (optional)" --> API
```

On *French For Dummies* (480 pages) the parser processes the whole book in about 7.5 s (16 ms per page) with no
errors. It produced about 10,900 English and 7,000 French segments, skipped 5,100 pronunciation guides, and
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

### Pronunciation guides in Nepali

Printed guides are written for English readers, so the app does not convert their letters. It takes the French phrase
before the guide, gets its sounds (IPA) from the espeak-ng that comes with Piper, and writes those in Nepali with a table
checked by a fluent reader (`backend/app/nepali.py`). The printed guide is compared with the French by sound, which shows
the words it belongs to and how they are linked: *comment allez-vous* is कोमाँ तालेभु, with the t that espeak leaves out.
On 111 pages of *French For Dummies* this worked for 1,014 of 1,048 guides; the others stay as printed. The spellings are
approximate, because Nepali has no letters for some French sounds. Another script needs one more table.

### Neural voices and MP3 export

Browser voices differ from one browser to the next, and some have no French voice at all. For the same natural
voices everywhere, install [Piper](https://github.com/OHF-Voice/piper1-gpl), a free text-to-speech engine that runs
offline on the CPU:

```bash
cd backend
pip install -r requirements-tts.txt   # about 160 MB (Piper, onnxruntime, lameenc for MP3)
```

Restart the server, open **Voice settings**, choose **Neural voices (Piper, offline)** and click **Install** for
each voice you want (about 60–75 MB each, downloaded once from Hugging Face). The defaults are Siwis and Pierre in
French, Kathleen and Joe in English; all voices and their licences are listed in [docs/voices.md](docs/voices.md).

- Dialogue characters get the female or male voice of their language; other lines get the voice you pick as narrator.
  A character of unknown gender gets the other gender than the narrator, so they never sound like the narrator.
- Synthesized lines are cached on disk (500 MB by default, `PDF_AUDIO_TTS_CACHE_MB`), so a line is only made once.
- On a laptop CPU Piper reads 8–14 seconds of speech per second of work, and the player prepares the next three
  lines while one plays, so there is no gap. If Piper fails, the player falls back to browser voices.
- **Export audio** (download button in the player) saves up to 30 pages as one MP3, with short pauses between
  lines and longer ones between pages. It needs no ffmpeg.

Piper is licensed under GPL-3.0, while this app is MIT: the app does not include or import Piper, it runs Piper's
own command-line program as a separate process, and only if you install it yourself. The one file that does import
Piper, `backend/helpers/espeak_ipa.py`, is a small program of its own under GPL-3.0-or-later, also run as a separate process.

On Windows with Anaconda Python, onnxruntime 1.21 and newer crash on import; `requirements-tts.txt` installs 1.20.1
on Windows for that reason. If the settings say Piper failed to start, run `pip install "onnxruntime<1.21"`.

## Quick start

Requirements: Python 3.12+, Node 20+.

```bash
# backend
cd backend
python -m venv .venv
.venv/Scripts/activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements-dev.txt
pip install -r requirements-ocr.txt   # optional: OCR for scanned PDFs (PyTorch, a few hundred MB)
pip install -r requirements-tts.txt   # optional: neural voices and MP3 export (Piper, about 160 MB)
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

## Running it as a public demo

By default the app is for one person on one computer: whoever can reach the server sees the whole library. Set
`PDF_AUDIO_HOSTED=1` before putting it on the internet. Then:

- every browser gets its own private library, tied to a random secret it keeps and sends with each request;
- PDFs, and audio made from them, are deleted after 3 hours without use (`PDF_AUDIO_KEEP_HOURS`);
- uploads are limited to 50 MB, 1,000 pages and 5 PDFs per visitor, and 10 GB in total (`PDF_AUDIO_MAX_UPLOAD_MB`,
  `PDF_AUDIO_MAX_BOOK_PAGES`, `PDF_AUDIO_MAX_BOOKS`, `PDF_AUDIO_MAX_DISK_MB`);
- slow work (uploads, OCR, speech, export) is queued and rate-limited, so one visitor cannot block the rest;
- neural voices are the default, and visitors cannot install others.

[`deploy/huggingface/`](deploy/huggingface) has the Dockerfile and Space README for Hugging Face Spaces.

### Visitor numbers (optional)

The demo can use Google Analytics to count visits and four actions: `sample_opened`, `pdf_uploaded`,
`playback_started` (once each time a book is opened) and `mp3_exported`. The local app never loads it.

1. In [Google Analytics](https://analytics.google.com), create a property with a **Web** data stream and turn
   **Enhanced measurement** off. It records page addresses by itself, and the reader's address contains the book's ID.
2. Set `PDF_AUDIO_GA_ID` to the Measurement ID (`G-…`). On Hugging Face: the Space's **Settings → Variables**.

Visitors are asked first, and nothing is loaded from Google Analytics unless they allow it. They can change their
answer at the bottom of the library page. File names, book titles and text are never sent.

## Project layout

```
backend/   FastAPI app, PDF parser, OCR + style CNN, tests, training script
deploy/    files for a public demo on Hugging Face Spaces
docs/      OCR benchmark, style-CNN report, neural voice list
frontend/  React + TypeScript + Vite reader and player
samples/   script that builds a copyright-free sample lesson PDF
```

## Roadmap

1. ✅ Reader, player, language tagging, pronunciation-guide skipping
2. ✅ Dialogue speakers and voices, speaker corrections, shadowing
3. ✅ Computer vision for scanned PDFs (docTR OCR + our own font-style CNN, free and local)
4. ⏸ Optional AI agent for unusual layouts (bring your own API key)
5. ✅ Neural voices (Piper, offline), audio cache, MP3 export
6. ⏳ Demo video (live demo ✅, installable PWA ✅, CI ✅)

## Copyright

This repository contains no textbook content. Use the app with PDFs you own. Uploaded books stay on your
machine (`backend/data/`, ignored by git). The demo uses an original sample lesson in `samples/`.

## License

The code in this repository is MIT, except `backend/helpers/espeak_ipa.py` (GPL-3.0-or-later). It depends on [PyMuPDF](https://github.com/pymupdf/PyMuPDF), which is AGPL-3.0 (or
commercial): if you run the app for others over a network, or distribute it together with PyMuPDF, you must offer them
the source code of what you run. Piper, if you install it, is GPL-3.0 and runs as a separate program.
