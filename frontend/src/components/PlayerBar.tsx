import { useEffect, useId, useRef, useState, type ReactNode, type RefObject } from 'react';
import {
  nextPage,
  nextSegment,
  goToPage,
  prevPage,
  prevSegment,
  setMode,
  setReadPhonetics,
  setRepeat,
  setShadow,
  setSpeed,
  togglePlay,
} from '../player/engine';
import { useNeural } from '../player/neuralStore';
import { SHADOW_TIMES, type ShadowTimes } from '../player/shadow';
import { SPEEDS, useCurrentSegment, usePlayer } from '../player/store';
import { languageName } from '../player/voices';
import type { ReadingMode } from '../types';
import { ExportDialog } from './ExportDialog';
import {
  DownloadIcon,
  MoreIcon,
  NextLineIcon,
  NextPageIcon,
  PauseIcon,
  PlayIcon,
  PrevLineIcon,
  PrevPageIcon,
  RepeatIcon,
  SettingsIcon,
  Spinner,
} from './Icons';
import { PageJump } from './PageJump';

type Props = { onOpenSettings: () => void };

/** Publish the bar's height as --player-h so notices and auto-scroll can avoid it. */
function usePublishHeight(ref: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const root = document.documentElement;
    const ro = new ResizeObserver(() => root.style.setProperty('--player-h', `${el.offsetHeight}px`));
    ro.observe(el);
    return () => {
      ro.disconnect();
      root.style.removeProperty('--player-h');
    };
  }, [ref]);
}

function Toggle({ pressed, onChange, label, children }: { pressed: boolean; onChange: (v: boolean) => void; label: string; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      aria-label={label}
      title={label}
      onClick={() => onChange(!pressed)}
      className={`inline-flex min-h-11 items-center gap-2 rounded-lg border px-3 text-sm font-medium transition-colors ${
        pressed
          ? 'border-metro bg-metro text-white dark:border-metro-light dark:bg-metro-light dark:text-night'
          : 'border-line bg-white text-metro hover:bg-metro-soft dark:border-night-3 dark:bg-night-2 dark:text-metro-light dark:hover:bg-night-3'
      }`}
    >
      {children}
    </button>
  );
}

export function PlayerBar({ onOpenSettings }: Props) {
  const barRef = useRef<HTMLDivElement>(null);
  usePublishHeight(barRef);
  const [moreOpen, setMoreOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  // MP3 export reads with Piper, so it is offered only when the server has it.
  const canExport = useNeural((s) => !!s.catalog?.engine.available);
  const optionsId = useId();
  const speedId = useId();
  const modeId = useId();
  const shadowId = useId();

  const book = usePlayer((s) => s.book);
  const page = usePlayer((s) => s.page);
  const playing = usePlayer((s) => s.playing);
  const speed = usePlayer((s) => s.speed);
  const repeat = usePlayer((s) => s.repeat);
  const shadow = usePlayer((s) => s.shadow);
  const shadowTurn = usePlayer((s) => s.shadowTurn);
  const mode = usePlayer((s) => s.mode);
  const readPhonetics = usePlayer((s) => s.readPhonetics);
  const status = usePlayer((s) => s.scriptStatus);
  const queueLength = usePlayer((s) => s.queue.length);
  const current = useCurrentSegment();

  if (!book) return null;
  const pages = book.pages;
  const target = languageName(book.target_lang);
  const baseName = languageName(book.base_lang);
  const loading = status === 'loading';

  return (
    <div
      ref={barRef}
      className="fixed inset-x-0 bottom-0 z-30 border-t border-line bg-white/95 pb-[env(safe-area-inset-bottom)] shadow-[0_-4px_16px_rgb(0_0_0/0.06)] backdrop-blur dark:border-night-3 dark:bg-night-2/95"
    >
      <div className="mx-auto flex max-w-7xl flex-col gap-1 px-2 py-1.5 sm:px-4 sm:py-2">
        <p className="hidden h-5 truncate text-xs text-stone-600 sm:block dark:text-stone-300" aria-live="off">
          {shadowTurn && current ? (
            <>
              <span className="rounded bg-signal px-1.5 py-0.5 font-semibold text-white">Your turn</span>{' '}
              Repeat aloud: {current.text}
            </>
          ) : current ? (
            <>
              <span className="font-semibold text-metro dark:text-metro-light">
                {current.lang.toUpperCase()}
                {current.speaker ? ` · ${current.speaker}` : ''}
              </span>{' '}
              {current.text}
            </>
          ) : loading ? (
            'Loading page…'
          ) : queueLength === 0 ? (
            'Nothing to read on this page.'
          ) : (
            ''
          )}
        </p>

        <div className="flex flex-wrap items-center justify-between gap-x-1 gap-y-1 sm:gap-x-2">
          <div className="flex items-center sm:gap-1">
            <button type="button" className="icon-btn" onClick={prevPage} disabled={page <= 0} aria-label="Previous page" title="Previous page (Page Up)">
              <PrevPageIcon />
            </button>
            <button type="button" className="icon-btn" onClick={prevSegment} aria-label="Previous line" title="Previous line (Left arrow)">
              <PrevLineIcon />
            </button>
            <button
              type="button"
              onClick={togglePlay}
              aria-label={playing ? 'Pause' : 'Play'}
              title={playing ? 'Pause (Space)' : 'Play (Space)'}
              className="inline-flex size-12 shrink-0 sm:mx-1 sm:size-13 items-center justify-center rounded-full bg-signal text-white shadow-md transition-colors hover:bg-signal-dark"
            >
              {playing && loading ? <Spinner size={24} /> : playing ? <PauseIcon size={26} /> : <PlayIcon size={26} />}
            </button>
            <button type="button" className="icon-btn" onClick={nextSegment} aria-label="Next line" title="Next line (Right arrow)">
              <NextLineIcon />
            </button>
            <button
              type="button"
              className="icon-btn"
              onClick={nextPage}
              disabled={page >= pages - 1}
              aria-label="Next page"
              title="Next page (Page Down)"
            >
              <NextPageIcon />
            </button>
          </div>

          <div className="flex items-center gap-1">
            <PageJump page={page} pages={pages} onJump={goToPage} />
            <button
              type="button"
              className="icon-btn md:hidden"
              aria-expanded={moreOpen}
              aria-controls={optionsId}
              aria-label={moreOpen ? 'Hide playback options' : 'Show playback options'}
              onClick={() => setMoreOpen((v) => !v)}
            >
              <MoreIcon />
            </button>
          </div>

          <div
            id={optionsId}
            className={`${moreOpen ? 'flex' : 'hidden'} w-full flex-wrap items-center gap-2 pb-1 md:flex md:w-auto md:pb-0`}
          >
            <label htmlFor={speedId} className="sr-only">
              Speed
            </label>
            <select
              id={speedId}
              className="field"
              value={speed}
              onChange={(e) => setSpeed(Number(e.target.value))}
              title="Speed (+ / -)"
            >
              {SPEEDS.map((s) => (
                <option key={s} value={s}>
                  {s}x
                </option>
              ))}
            </select>

            <label htmlFor={modeId} className="sr-only">
              Reading mode
            </label>
            <select id={modeId} className="field" value={mode} onChange={(e) => setMode(e.target.value as ReadingMode)}>
              <option value="all">Everything</option>
              <option value="target">{target} only</option>
              <option value="base">{baseName} only</option>
            </select>

            <Toggle pressed={repeat} onChange={setRepeat} label="Repeat current line">
              <RepeatIcon size={18} />
              <span className="lg:inline">Repeat</span>
            </Toggle>

            <label htmlFor={shadowId} className="sr-only">
              Shadowing: repeat each {target} line aloud
            </label>
            <select
              id={shadowId}
              className="field"
              value={shadow}
              onChange={(e) => setShadow(Number(e.target.value) as ShadowTimes)}
              title={`Shadowing: hear each ${target} line, then repeat it aloud in the pause`}
            >
              {SHADOW_TIMES.map((n) => (
                <option key={n} value={n}>
                  {n === 0 ? 'Shadowing off' : `Shadow ${n}x`}
                </option>
              ))}
            </select>

            <Toggle pressed={readPhonetics} onChange={setReadPhonetics} label="Read pronunciation guides">
              <span>Pronunciation</span>
            </Toggle>

            {canExport && (
              <button
                type="button"
                className="icon-btn"
                onClick={() => setExportOpen(true)}
                aria-label="Export audio as MP3"
                title="Export audio as MP3"
              >
                <DownloadIcon />
              </button>
            )}

            <button type="button" className="icon-btn" onClick={onOpenSettings} aria-label="Voice settings" title="Voice settings">
              <SettingsIcon />
            </button>
          </div>
        </div>
      </div>
      {canExport && <ExportDialog open={exportOpen} onClose={() => setExportOpen(false)} />}
    </div>
  );
}
