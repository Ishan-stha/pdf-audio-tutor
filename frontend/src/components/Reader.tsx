import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from 'react';
import { bookFileUrl, errorMessage, getBook } from '../api';
import { useKeyboardShortcuts } from '../hooks/useKeyboardShortcuts';
import { usePdfDocument } from '../hooks/usePdfDocument';
import { closeBook, followReading, loadScript, openBook, playFrom, playFromPage, queueFor } from '../player/engine';
import { loadSpeakerOverrides } from '../player/speakers';
import { readJson, writeJson } from '../player/storage';
import { usePageScripts, usePlayer } from '../player/store';
import type { Book } from '../types';
import { AppHeader } from './AppHeader';
import { AlertIcon, ArrowDownIcon, ArrowUpIcon, BackIcon, CloseIcon, PanelIcon, Spinner } from './Icons';
import { PdfScroller } from './PdfScroller';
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

/**
 * On phones the script panel docks at the bottom of the screen, over the pages: publish its
 * height as --panel-cover so scrolling and the "Back to current line" button keep clear of it.
 */
function usePanelCover(ref: RefObject<HTMLElement | null>, docked: boolean) {
  useEffect(() => {
    const root = document.documentElement;
    const el = ref.current;
    if (!docked || !el) {
      root.style.removeProperty('--panel-cover');
      return;
    }
    const wide = window.matchMedia('(min-width: 64rem)'); // lg: the panel sits beside the pages
    const update = () => root.style.setProperty('--panel-cover', wide.matches ? '0px' : `${el.offsetHeight + 8}px`);
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    wide.addEventListener('change', update);
    return () => {
      ro.disconnect();
      wide.removeEventListener('change', update);
      root.style.removeProperty('--panel-cover');
    };
  }, [ref, docked]);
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
  const currentId = usePlayer((s) => s.currentId);
  const queue = usePlayer((s) => s.queue);
  const readPhonetics = usePlayer((s) => s.readPhonetics);
  const mode = usePlayer((s) => s.mode);
  const ttsAvailable = usePlayer((s) => s.ttsAvailable);
  const playing = usePlayer((s) => s.playing);
  const follow = usePlayer((s) => s.follow);
  const viewPage = usePlayer((s) => s.viewPage);
  const playableIds = useMemo(() => new Set(queue.map((s) => s.id)), [queue]);
  const onSelect = useCallback((id: string) => playFrom(id), []);

  const asideRef = useRef<HTMLElement>(null);
  usePanelCover(asideRef, panelOpen && book !== null);

  // The script panel shows the page on screen: the page being read while the view follows
  // the reading, otherwise the page the user scrolled to.
  const panelPage = follow ? page : viewPage;
  const showingReading = panelPage === page;
  const otherScript = usePageScripts((s) => (showingReading ? null : (s.byPage[panelPage] ?? null)));
  const [otherError, setOtherError] = useState<{ page: number; message: string } | null>(null);
  useEffect(() => {
    if (!book || showingReading || otherScript) return;
    let cancelled = false;
    setOtherError(null);
    loadScript(panelPage).catch((err: unknown) => {
      if (!cancelled) setOtherError({ page: panelPage, message: errorMessage(err) });
    });
    return () => {
      cancelled = true;
    };
  }, [book, showingReading, otherScript, panelPage]);
  const otherPlayable = useMemo(
    () => new Set(otherScript ? queueFor(otherScript).map((s) => s.id) : []),
    // mode and readPhonetics are deps because they change what queueFor() returns.
    [otherScript, mode, readPhonetics],
  );
  const onSelectOther = useCallback((id: string) => playFromPage(panelPage, id), [panelPage]);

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
        <section className="min-w-0 flex-1" aria-label={`${book.title}, ${book.pages} ${book.pages === 1 ? 'page' : 'pages'}`}>
          {!ttsAvailable && (
            <Banner tone="warn">
              This browser cannot speak text aloud. You can still browse the pages; for audio, use Microsoft Edge or
              Google Chrome.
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
            <PdfScroller key={book.id} doc={pdf.doc} pages={book.pages} />
          ) : (
            <div className="flex h-[60vh] items-center justify-center gap-2 rounded-sm bg-white text-stone-500 shadow-sm dark:bg-night-2">
              <Spinner /> Loading PDF…
            </div>
          )}
          {playing && !follow && (
            // Reading goes on while the user looks at another part of the book.
            <div className="pointer-events-none sticky bottom-[calc(var(--player-h,6rem)+var(--panel-cover,0px)+1rem)] z-20 flex h-0 justify-center">
              <button
                type="button"
                onClick={followReading}
                className="pointer-events-auto inline-flex min-h-11 -translate-y-full items-center gap-2 rounded-full bg-metro px-4 text-sm font-semibold text-white shadow-lg transition-colors hover:bg-metro-dark dark:bg-metro-light dark:text-night dark:hover:bg-white"
              >
                {page < viewPage ? <ArrowUpIcon size={18} /> : <ArrowDownIcon size={18} />}
                Back to current line · page {page + 1}
              </button>
            </div>
          )}
        </section>

        {panelOpen && (
          <aside
            ref={asideRef}
            id="script-panel"
            aria-label="Page script"
            className="sticky bottom-[calc(var(--player-h,6rem)+0.5rem)] z-20 flex h-[42dvh] min-h-56 flex-col overflow-hidden rounded-2xl border border-line bg-white shadow-lg lg:top-[calc(var(--header-h)+1rem)] lg:bottom-auto lg:z-auto lg:h-[calc(100dvh-var(--header-h)-var(--player-h,6rem)-2rem)] lg:w-96 lg:shrink-0 lg:shadow-sm dark:border-night-3 dark:bg-night-2"
          >
            <div className="flex items-center justify-between border-b border-line py-1 pr-1 pl-4 dark:border-night-3">
              <h2 className="text-lg font-bold text-metro dark:text-metro-light">
                Script <span className="font-sans text-sm font-normal text-stone-500 dark:text-stone-400">· page {panelPage + 1}</span>
              </h2>
              <button type="button" className="icon-btn" onClick={() => setPanelOpen(false)} aria-label="Hide script panel">
                <CloseIcon size={20} />
              </button>
            </div>
            <div className="min-h-0 flex-1">
              {showingReading ? (
                <ScriptPanel
                  key={panelPage}
                  script={scriptForPage}
                  loading={status === 'loading'}
                  currentId={currentId}
                  playableIds={playableIds}
                  readPhonetics={readPhonetics}
                  onSelect={onSelect}
                />
              ) : (
                <ScriptPanel
                  key={panelPage}
                  script={otherScript}
                  loading={!otherScript && otherError?.page !== panelPage}
                  currentId={null}
                  playableIds={otherPlayable}
                  readPhonetics={readPhonetics}
                  onSelect={onSelectOther}
                />
              )}
            </div>
          </aside>
        )}
      </main>
      <PlayerBar onOpenSettings={() => setSettingsOpen(true)} />
      <SettingsDialog open={settingsOpen} onClose={() => setSettingsOpen(false)} />
    </>
  );
}
