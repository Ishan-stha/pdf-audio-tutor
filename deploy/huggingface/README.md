---
title: PDF Audio Tutor
emoji: 🎧
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: true
license: agpl-3.0
short_description: Hear your language textbook, each line in the right voice
---

# PDF Audio Tutor

Upload the PDF of a French textbook and hear every line: English explanations in an English voice, French in a
French voice, and each dialogue character with their own. Pronunciation guides like *(bohN-zhoohr)* are skipped.
Scanned pages are read with OCR and a small CNN that restores bold and italic.

Press **Try the sample lesson** to start.

- **Source code and how it works:** https://github.com/Ishan-stha/pdf-audio-tutor
- **Your PDFs:** only the browser that uploaded a PDF can open it. It is deleted after 3 hours without use, and
  whenever the demo restarts. Please upload only PDFs you are allowed to use, and nothing confidential.
- **Analytics:** the demo may ask to use Google Analytics cookies to count visits and features used. Nothing is loaded
  from Google Analytics unless you allow it, and your PDFs, their names and their text are never sent to it.
- **Limits of this demo:** 50 MB and 1,000 pages per PDF, 5 PDFs per visitor, MP3 export of 10 pages at a time.
  Run the app on your own computer for none of these.
- **Licences:** the app's own code is MIT. It uses PyMuPDF (AGPL-3.0), so this demo as a whole is under AGPL-3.0.
  Piper (GPL-3.0) runs as a separate program.
  [Voice credits and licences](https://github.com/Ishan-stha/pdf-audio-tutor/blob/main/docs/voices.md).
