import { useEffect, useId, useRef, useState } from 'react';
import { track } from '../analytics';
import { errorMessage, exportAudio, prepareExport, type ExportBody } from '../api';
import { parsePageRange } from '../player/neural';
import { useNeural } from '../player/neuralStore';
import { useSpeakers } from '../player/speakers';
import { usePlayer } from '../player/store';
import { languageName } from '../player/voices';
import { useServer } from '../server';
import type { ReadingMode } from '../types';
import { Spinner } from './Icons';
import { Modal } from './Modal';

type Phase =
  | { kind: 'form' }
  | { kind: 'working'; label: string; done: number; total: number }
  | { kind: 'done'; filename: string; seconds: number; skipped: number }
  | { kind: 'error'; message: string };

function duration(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds % 60);
  return m > 0 ? `${m} min ${s} s` : `${s} s`;
}

function download(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.append(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

/** Ask for a page range and reading mode, synthesize page by page with progress, then download one MP3. */
export function ExportDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const book = usePlayer((s) => s.book);
  const maxPages = useServer((s) => s.export_max_pages);
  const [first, setFirst] = useState('');
  const [last, setLast] = useState('');
  const [mode, setMode] = useState<ReadingMode>('all');
  const [phase, setPhase] = useState<Phase>({ kind: 'form' });
  const abort = useRef<AbortController | null>(null);
  const firstId = useId();
  const lastId = useId();
  const modeId = useId();

  // Start from the page being read and the player's reading mode each time the dialog opens.
  // (Only on opening: the player may turn pages while an export runs.)
  useEffect(() => {
    if (!open) return;
    const s = usePlayer.getState();
    setFirst(String(s.page + 1));
    setLast(String(s.page + 1));
    setMode(s.mode);
    setPhase({ kind: 'form' });
  }, [open]);

  if (!book) return null;
  const range = parsePageRange(first, last, book.pages, maxPages);
  const working = phase.kind === 'working';

  const close = () => {
    abort.current?.abort();
    abort.current = null;
    onClose();
  };

  const start = async () => {
    if ('error' in range) return;
    const ctrl = new AbortController();
    abort.current = ctrl;
    const body: ExportBody = {
      first_page: range.first,
      last_page: range.last,
      mode,
      read_phonetics: usePlayer.getState().readPhonetics,
      voices: useNeural.getState().settings.voices,
      genders: useSpeakers.getState().overrides,
    };
    const total = range.last - range.first + 1;
    try {
      for (let p = range.first; p <= range.last; p++) {
        setPhase({ kind: 'working', label: `Reading page ${p} (${p - range.first + 1} of ${total})…`, done: p - range.first, total });
        await prepareExport(book.id, body, p, ctrl.signal);
      }
      setPhase({ kind: 'working', label: 'Making the MP3…', done: total, total });
      const result = await exportAudio(book.id, body, ctrl.signal);
      if (ctrl.signal.aborted) return;
      download(result.blob, result.filename);
      track('mp3_exported');
      setPhase({ kind: 'done', filename: result.filename, seconds: result.seconds, skipped: result.skipped });
    } catch (err) {
      if (ctrl.signal.aborted) return;
      setPhase({ kind: 'error', message: errorMessage(err) });
    } finally {
      if (abort.current === ctrl) abort.current = null;
    }
  };

  const footer =
    phase.kind === 'done' ? (
      <button type="button" className="btn btn-primary" onClick={close}>
        Done
      </button>
    ) : (
      <>
        <button type="button" className="btn btn-secondary" onClick={close}>
          Cancel
        </button>
        <button type="button" className="btn btn-primary" disabled={working || 'error' in range} onClick={() => void start()}>
          {working ? <Spinner size={18} /> : null}
          Export MP3
        </button>
      </>
    );

  return (
    <Modal open={open} title="Export audio" onClose={close} footer={footer}>
      <div className="flex flex-col gap-4 text-sm">
        <p>
          Save pages as one MP3, read with your neural voices the way the player reads them. Short pauses separate
          lines, longer ones separate pages. Up to {maxPages} pages at a time.
        </p>
        <fieldset className="flex flex-wrap items-end gap-3" disabled={working}>
          <div className="flex flex-col gap-1">
            <label htmlFor={firstId} className="font-semibold">
              From page
            </label>
            <input
              id={firstId}
              className="field w-24"
              type="number"
              inputMode="numeric"
              min={1}
              max={book.pages}
              value={first}
              onChange={(e) => setFirst(e.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor={lastId} className="font-semibold">
              To page
            </label>
            <input
              id={lastId}
              className="field w-24"
              type="number"
              inputMode="numeric"
              min={1}
              max={book.pages}
              value={last}
              onChange={(e) => setLast(e.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor={modeId} className="font-semibold">
              Read
            </label>
            <select id={modeId} className="field" value={mode} onChange={(e) => setMode(e.target.value as ReadingMode)}>
              <option value="all">Everything</option>
              <option value="target">{languageName(book.target_lang)} only</option>
              <option value="base">{languageName(book.base_lang)} only</option>
            </select>
          </div>
        </fieldset>
        {'error' in range && (first || last) && <p className="text-amber-800 dark:text-amber-300">{range.error}</p>}

        {phase.kind === 'working' && (
          <div className="flex flex-col gap-1.5" role="status" aria-live="polite">
            <span className="flex items-center gap-2">
              <Spinner size={16} /> {phase.label}
            </span>
            <progress className="h-2 w-full accent-metro" max={phase.total + 1} value={phase.done} />
            <span className="text-xs text-stone-600 dark:text-stone-300">
              New lines take a moment to synthesize; lines you have already heard come from the cache.
            </span>
          </div>
        )}
        {phase.kind === 'done' && (
          <p role="status">
            Saved <span className="font-semibold">{phase.filename}</span> ({duration(phase.seconds)} of audio).
            {phase.skipped > 0 && ` ${phase.skipped} lines in languages without a neural voice were left out.`}
          </p>
        )}
        {phase.kind === 'error' && (
          <p role="alert" className="text-red-700 dark:text-red-300">
            {phase.message}
          </p>
        )}
      </div>
    </Modal>
  );
}
