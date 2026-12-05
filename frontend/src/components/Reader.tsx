import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { bookFileUrl, errorMessage, getBook } from '../api';
import { useKeyboardShortcuts } from '../hooks/useKeyboardShortcuts';
import { usePdfDocument } from '../hooks/usePdfDocument';
import { closeBook, openBook, playFrom, reloadPage } from '../player/engine';
import { loadSpeakerOverrides } from '../player/speakers';
import { readJson, writeJson } from '../player/storage';
import { usePlayer } from '../player/store';
import type { Book } from '../types';
import { AppHeader } from './AppHeader';
import { AlertIcon, BackIcon, CloseIcon, PanelIcon, Spinner } from './Icons';
import { PdfPage } from './PdfPage';
import { PlayerBar } from './PlayerBar';
import { ScriptPanel } from './ScriptPanel';
import { SettingsDialog } from './SettingsDialog';

type Props = { bookId: string; onBack: () => void };

function Banner({ tone, children }: { tone: 'warn' | 'info'; children: ReactNode }) {
  return (
    <div
      className={`mb-3 flex items-start gap-2 rounded-xl border px-3 py-2.5 text-sm ${
        tone === 'warn'
          ? 'border-amber-400/70 bg-amber-50 text-amber-950 dark:border-amber-500/50 dark:bg-amber-950 dark:text-amber-100'
          : 'border-metro/20 bg-metro-soft text-metro-dark dark:border-night-3 dark:bg-night-2 dark:text-stone-100'
      }`}
    >
      <AlertIcon size={18} className="mt-0.5 shrink-0" />
      <div className="flex-1">{children}</div>
    </div>
  );
}

export function Reader({ bookId, onBack }: Props) {
  const [book, setBook] = useState<Book | null>(null);
  const [bookError, setBookError] = useState<string | null>(null);
  const [panelOpen, setPanelOpen] = useState(() => readJson<boolean>('panelOpen', true));
  const [settingsOpen, setSettingsOpen] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setBook(null);
    setBookError(null);
    loadSpeakerOverrides(bookId);
    getBook(bookId).then(
      (b) => {
        if (cancelled) return;
        setBook(b);
        void openBook(b);
      },
      (err: unknown) => {
        if (!cancelled) setBookError(errorMessage(err));
      },
    );
    return () => {
      cancelled = true;
      closeBook();
    };
  }, [bookId]);

  useEffect(() => writeJson('panelOpen', panelOpen), [panelOpen]);
  useKeyboardShortcuts(book !== null && !settingsOpen);

  const pdf = usePdfDocument(book ? bookFileUrl(book.id) : null);
  const page = usePlayer((s) => s.page);
  const script = usePlayer((s) => s.script);
  const status = usePlayer((s) => s.scriptStatus);
  const scriptError = usePlayer((s) => s.scriptError);
  const currentId = usePlayer((s) => s.currentId);
  const queue = usePlayer((s) => s.queue);
  const readPhonetics = usePlayer((s) => s.readPhonetics);
  const ttsAvailable = usePlayer((s) => s.ttsAvailable);
  const playableIds = useMemo(() => new Set(queue.map((s) => s.id)), [queue]);
  const onSelect = useCallback((id: string) => playFrom(id), []);

  const header = (
    <AppHeader
      title={book?.title}
      left={
        <button type="button" onClick={onBack} className="icon-btn text-white hover:bg-white/10 dark:text-white dark:hover:bg-white/10" aria-label="Back to library">
          <BackIcon />
        </button>
      }
      right={
        book && (
          <button
            type="button"
            onClick={() => setPanelOpen((v) => !v)}
            aria-pressed={panelOpen}
            aria-controls="script-panel"
            className="inline-flex min-h-11 items-center gap-2 rounded-lg px-3 text-sm font-medium text-white hover:bg-white/10"
          >
            <PanelIcon size={20} />
            <span className="hidden sm:inline">{panelOpen ? 'Hide script' : 'Show script'}</span>
            <span className="sr-only sm:hidden">{panelOpen ? 'Hide script' : 'Show script'}</span>
          </button>
        )
      }
    />
  );

  if (bookError) {
    return (
      <>
        {header}
        <main className="mx-auto max-w-xl px-4 py-12 text-center">
          <p role="alert" className="mb-4 text-red-800 dark:text-red-300">
            Could not open this book: {bookError}
          </p>
          <button type="button" className="btn btn-primary" onClick={onBack}>
            Back to library
          </button>
        </main>
      </>
    );
  }

  if (!book) {
    return (
      <>
        {header}
        <main className="flex items-center justify-center gap-2 py-16 text-stone-500 dark:text-stone-400">
          <Spinner /> Opening book…
        </main>
      </>
    );
  }

  const scriptForPage = script && script.page === page ? script : null;

  return (
    <>
      {header}
      <main className="mx-auto flex w-full max-w-7xl flex-col gap-4 px-2 pt-3 pb-[calc(var(--player-h,6rem)+1.5rem)] sm:px-4 sm:pt-4 lg:flex-row lg:items-start">
        <section className="min-w-0 flex-1" aria-label={`Page ${page + 1} of ${book.pages}`}>
          {!ttsAvailable && (
            <Banner tone="warn">
              This browser cannot speak text aloud. You can still browse the pages; for audio, use Microsoft Edge or
              Google Chrome.
            </Banner>
          )}
          {scriptForPage?.needs_ocr && (
            <Banner tone="info">
              <strong>Scanned page.</strong> Page {page + 1} is an image without a text layer, and OCR found no text
              on it (or OCR is not installed). Playback skips to the next page.
            </Banner>
          )}
          {scriptForPage?.source === 'ocr' && (
            <Banner tone="info">
              <strong>Read with OCR.</strong> Page {page + 1} is a scanned image, so its text was recognised by computer
              vision. A few words may be misread, and French phrases are detected without bold or italic hints.
            </Banner>
          )}
          {status === 'error' && (
            <Banner tone="warn">
              <p>Could not load the text of page {page + 1}: {scriptError}</p>
              <button type="button" className="btn btn-secondary mt-2" onClick={reloadPage}>
                Try again
              </button>
            </Banner>
          )}
          {pdf.error ? (
            <Banner tone="warn">
              <p>{pdf.error}</p>
              <button type="button" className="btn btn-secondary mt-2" onClick={pdf.retry}>
                Try again
              </button>
            </Banner>
          ) : pdf.doc ? (
            <PdfPage
              doc={pdf.doc}
              pageIndex={page}
              script={scriptForPage}
              currentId={currentId}
              playableIds={playableIds}
              onSelect={onSelect}
            />
          ) : (
            <div className="flex h-[60vh] items-center justify-center gap-2 rounded-sm bg-white text-stone-500 shadow-sm dark:bg-night-2">
              <Spinner /> Loading PDF…
            </div>
          )}
        </section>

        {panelOpen && (
          <aside
            id="script-panel"
            aria-label="Page script"
            className="flex h-[55vh] min-h-72 flex-col overflow-hidden rounded-2xl border border-line bg-white shadow-sm lg:sticky lg:top-[calc(var(--header-h)+1rem)] lg:h-[calc(100dvh-var(--header-h)-var(--player-h,6rem)-2rem)] lg:w-96 lg:shrink-0 dark:border-night-3 dark:bg-night-2"
          >
            <div className="flex items-center justify-between border-b border-line py-1 pr-1 pl-4 dark:border-night-3">
              <h2 className="text-lg font-bold text-metro dark:text-metro-light">
                Script <span className="font-sans text-sm font-normal text-stone-500 dark:text-stone-400">· page {page + 1}</span>
              </h2>
              <button type="button" className="icon-btn" onClick={() => setPanelOpen(false)} aria-label="Hide script panel">
                <CloseIcon size={20} />
              </button>
            </div>
            <div className="min-h-0 flex-1">
              <ScriptPanel
                script={scriptForPage}
                loading={status === 'loading'}
                currentId={currentId}
                playableIds={playableIds}
                readPhonetics={readPhonetics}
                onSelect={onSelect}
              />
            </div>
          </aside>
        )}
      </main>
      <PlayerBar onOpenSettings={() => setSettingsOpen(true)} />
      <SettingsDialog open={settingsOpen} onClose={() => setSettingsOpen(false)} />
    </>
  );
}
