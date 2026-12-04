# PDF Audio Tutor: frontend

React 19 + TypeScript + Vite, Tailwind CSS v4, Zustand, pdf.js. Reads every line of a PDF language
textbook aloud with the browser's Web Speech API, highlighting each line on the page.

## Run

Requires Node 22.13+ (Node 24 recommended) and the backend running on `http://127.0.0.1:8000`
(the dev server proxies `/api` there).

```sh
npm install
npm run dev        # http://localhost:5173
```

Other scripts:

```sh
npm run build        # type-check (tsc -b) and build to dist/
npm run preview      # serve the build (also proxies /api)
npm run typecheck    # type-check only
npm run check:logic  # quick checks of queue filtering, text chunking and voice picking
```

Best voices: Microsoft Edge (free natural online voices) or Chrome. On Windows, more voices can be
added in Settings > Time & language > Speech.

## Layout

- `src/api.ts`, `src/types.ts`: backend client and types
- `src/player/engine.ts`: playback engine (speech, queue, page turning)
- `src/player/store.ts`: Zustand state, persisted preferences, notices
- `src/player/queue.ts`, `src/player/voices.ts`: pure helpers (queue filter, chunking, voice choice)
- `src/components/`: Library, Reader, PdfPage, SegmentOverlay, ScriptPanel, PlayerBar, SettingsDialog, ...

Keyboard (reader): Space play/pause, Left/Right previous/next line, PageUp/PageDown previous/next page,
`+`/`-` speed.
