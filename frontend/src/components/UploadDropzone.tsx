import { useId, useRef, useState, type DragEvent } from 'react';
import { errorMessage, uploadBook } from '../api';
import { useServer } from '../server';
import type { Book } from '../types';
import { AlertIcon, Spinner, UploadIcon } from './Icons';

type Props = { onUploaded: (book: Book) => void; disabled?: boolean };

function isPdf(file: File): boolean {
  return file.type === 'application/pdf' || file.name.toLowerCase().endsWith('.pdf');
}

/** Drag-and-drop or file-picker PDF upload with progress and errors. */
export function UploadDropzone({ onUploaded, disabled }: Props) {
  const maxMb = useServer((s) => s.max_upload_mb);
  const inputRef = useRef<HTMLInputElement>(null);
  const inputId = useId();
  const [dragging, setDragging] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function handleFile(file: File | undefined) {
    if (!file || busy) return;
    setError(null);
    if (!isPdf(file)) {
      setError(`"${file.name}" is not a PDF. Please choose a .pdf file.`);
      return;
    }
    if (file.size > maxMb * 1024 * 1024) {
      setError(`That file is larger than ${maxMb} MB.`);
      return;
    }
    setBusy(file.name);
    setProgress(0);
    try {
      const book = await uploadBook(file, setProgress);
      onUploaded(book);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
      setProgress(null);
      if (inputRef.current) inputRef.current.value = '';
    }
  }

  function onDrop(e: DragEvent<HTMLLabelElement>) {
    e.preventDefault();
    setDragging(false);
    if (disabled) return;
    void handleFile(e.dataTransfer.files[0]);
  }

  const pct = progress == null ? null : Math.round(progress * 100);
  const processing = busy != null && pct === 100;

  return (
    <div>
      <label
        htmlFor={inputId}
        onDragOver={(e) => {
          e.preventDefault();
          if (!disabled) setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={`flex min-h-44 cursor-pointer flex-col items-center justify-center gap-3 rounded-2xl border-2 border-dashed px-6 py-8 text-center transition-colors focus-within:outline-3 focus-within:outline-offset-2 focus-within:outline-metro dark:focus-within:outline-metro-light ${
          dragging
            ? 'border-metro bg-metro-soft dark:border-metro-light dark:bg-night-3'
            : 'border-metro/30 bg-white hover:border-metro/60 dark:border-night-3 dark:bg-night-2 dark:hover:border-metro-light/50'
        } ${busy || disabled ? 'pointer-events-none opacity-80' : ''}`}
      >
        <input
          ref={inputRef}
          id={inputId}
          type="file"
          accept="application/pdf,.pdf"
          className="sr-only"
          disabled={Boolean(busy) || disabled}
          onChange={(e) => void handleFile(e.target.files?.[0])}
        />
        {busy ? (
          <>
            <Spinner size={28} className="text-metro dark:text-metro-light" />
            <p className="font-semibold">
              {processing ? 'Processing' : 'Uploading'} <span className="break-all">{busy}</span>
            </p>
            {pct != null && !processing && (
              <div className="w-full max-w-xs">
                <div
                  className="h-2 overflow-hidden rounded-full bg-metro-soft dark:bg-night-3"
                  role="progressbar"
                  aria-label="Upload progress"
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={pct}
                >
                  <div className="h-full rounded-full bg-metro transition-[width] dark:bg-metro-light" style={{ width: `${pct}%` }} />
                </div>
                <p className="mt-1 text-xs text-stone-500 dark:text-stone-400">{pct}%</p>
              </div>
            )}
            {processing && <p className="text-sm text-stone-500 dark:text-stone-400">Reading the PDF on the server…</p>}
          </>
        ) : (
          <>
            <span className="inline-flex size-12 items-center justify-center rounded-full bg-metro-soft text-metro dark:bg-night-3 dark:text-metro-light">
              <UploadIcon />
            </span>
            <span className="text-base font-semibold">
              Drop a PDF here, or <span className="text-metro underline underline-offset-2 dark:text-metro-light">choose a file</span>
            </span>
            <span className="text-sm text-stone-500 dark:text-stone-400">A language textbook or lesson, up to {maxMb} MB</span>
          </>
        )}
      </label>
      {error && (
        <p role="alert" className="mt-3 flex items-start gap-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-900 dark:bg-red-950 dark:text-red-100">
          <AlertIcon size={18} className="mt-0.5 shrink-0" />
          {error}
        </p>
      )}
    </div>
  );
}
