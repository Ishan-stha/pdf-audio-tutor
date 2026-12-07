import { memo, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import type { PDFDocumentProxy, PDFPageProxy, RenderTask } from 'pdfjs-dist';
import type { PageScript } from '../types';
import { AlertIcon, Spinner } from './Icons';
import { SegmentOverlay } from './SegmentOverlay';

/** A page's size in PDF points. */
export type PageSize = { width: number; height: number };

type Props = {
  doc: PDFDocumentProxy;
  /** 0-based */
  pageIndex: number;
  /** CSS width of the page column */
  width: number;
  /** The book's usual page size; the page uses its own size once it has loaded. */
  size: PageSize;
  /** Near the screen: draw it. Pages further away are empty boxes of the right size. */
  near: boolean;
  /** This page's script, when it is loaded (always for the page being read). */
  script: PageScript | null;
  currentId: string | null;
  playableIds: ReadonlySet<string> | null;
  /** The text of the page being read could not be loaded. */
  error: string | null;
  onRetry: () => void;
  onSelect: (pageIndex: number, segmentId: string) => void;
};

const NO_IDS: ReadonlySet<string> = new Set();
/** How long a page must stay near the screen before it is first drawn. */
const DRAW_DELAY_MS = 120;

function PageNote({ tone, children }: { tone: 'warn' | 'info'; children: ReactNode }) {
  return (
    <div
      className={`absolute inset-x-2 top-2 z-10 flex items-start gap-2 rounded-lg border px-3 py-2 text-xs shadow-sm sm:inset-x-auto sm:right-2 sm:max-w-md ${
        tone === 'warn'
          ? 'border-amber-400/70 bg-amber-50 text-amber-950 dark:border-amber-500/50 dark:bg-amber-950 dark:text-amber-100'
          : 'border-metro/20 bg-metro-soft/95 text-metro-dark dark:border-night-3 dark:bg-night-2 dark:text-stone-100'
      }`}
    >
      <AlertIcon size={16} className="mt-px shrink-0" />
      <div className="flex-1">{children}</div>
    </div>
  );
}

/**
 * One PDF page in the scrolling page view, drawn with pdf.js when it is near the screen,
 * fitted to the column width and crisp on HiDPI screens. Notes about the page (scanned,
 * read with OCR, text failed to load) sit at its top.
 */
export const PdfPage = memo(function PdfPage({
  doc,
  pageIndex,
  width,
  size,
  near,
  script,
  currentId,
  playableIds,
  error,
  onRetry,
  onSelect,
}: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [page, setPage] = useState<PDFPageProxy | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);
  const [renderedWidth, setRenderedWidth] = useState(0);
  const drawn = useRef(false);

  // Load the page object when the page first comes near the screen.
  useEffect(() => {
    if (!near || page) return;
    let cancelled = false;
    setPageError(null);
    doc.getPage(pageIndex + 1).then(
      (p) => {
        if (!cancelled) setPage(p);
      },
      () => {
        if (!cancelled) setPageError('Could not draw this page.');
      },
    );
    return () => {
      cancelled = true;
    };
  }, [doc, pageIndex, near, page]);

  const base = useMemo<PageSize>(() => {
    if (!page) return size;
    const vp = page.getViewport({ scale: 1 });
    return { width: vp.width, height: vp.height };
  }, [page, size]);
  const scale = width > 0 && base.width > 0 ? width / base.width : 0;
  const cssHeight = base.height * scale;

  // Far pages give their canvas memory back; they are drawn again when they come near.
  useEffect(() => {
    if (near) return;
    drawn.current = false;
    setRenderedWidth(0);
  }, [near]);

  // Render off-screen, then copy, so resizing never flashes a blank page. A page is first
  // drawn only after it has stayed near the screen for a moment, so pages flying past
  // during a fast scroll are not drawn (drawing runs on the main thread and would stutter).
  useEffect(() => {
    if (!near || !page || scale <= 0) return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    let task: RenderTask | null = null;
    let cancelled = false;
    const draw = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 3);
      const viewport = page.getViewport({ scale: scale * dpr });
      const buffer = document.createElement('canvas');
      buffer.width = Math.floor(viewport.width);
      buffer.height = Math.floor(viewport.height);
      task = page.render({ canvas: buffer, viewport });
      task.promise.then(
        () => {
          task = null;
          if (cancelled) return;
          canvas.width = buffer.width;
          canvas.height = buffer.height;
          canvas.getContext('2d')?.drawImage(buffer, 0, 0);
          drawn.current = true;
          setRenderedWidth(width);
        },
        (err: unknown) => {
          task = null;
          if (cancelled || (err instanceof Error && err.name === 'RenderingCancelledException')) return;
          setPageError('Could not draw this page.');
        },
      );
    };
    const timer = window.setTimeout(draw, drawn.current ? 0 : DRAW_DELAY_MS);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
      task?.cancel();
    };
  }, [near, page, scale, width]);

  const ready = near && renderedWidth > 0;
  const label = `Page ${pageIndex + 1}`;

  return (
    <div
      data-page={pageIndex}
      data-near={near || undefined}
      className="relative mx-auto shrink-0 overflow-hidden rounded-sm bg-white shadow-[0_1px_3px_rgb(0_0_0/0.12),0_8px_24px_rgb(0_0_0/0.06)]"
      style={{ width: width || '100%', height: cssHeight || undefined, minHeight: cssHeight ? undefined : '60vh' }}
    >
      {near && (
        <canvas
          ref={canvasRef}
          className={`block h-full w-full transition-opacity duration-200 ${ready ? 'opacity-100' : 'opacity-30'}`}
          role="img"
          aria-label={label}
        />
      )}
      {script && script.page === pageIndex && scale > 0 && (
        <SegmentOverlay
          segments={script.segments}
          scale={scale}
          currentId={currentId}
          playable={playableIds ?? NO_IDS}
          onSelect={(id) => onSelect(pageIndex, id)}
        />
      )}
      {near && !ready && !pageError && (
        <div className="absolute inset-0 flex items-center justify-center text-metro">
          <Spinner size={28} />
          <span className="sr-only">Drawing {label.toLowerCase()}…</span>
        </div>
      )}
      {pageError && (
        <div role="alert" className="absolute inset-0 flex items-center justify-center gap-2 p-6 text-center text-red-800">
          <AlertIcon size={18} />
          {pageError}
        </div>
      )}
      {error ? (
        <PageNote tone="warn">
          <p>
            Could not load the text of page {pageIndex + 1}: {error}
          </p>
          <button type="button" className="btn btn-secondary mt-2 min-h-9" onClick={onRetry}>
            Try again
          </button>
        </PageNote>
      ) : script?.needs_ocr ? (
        <PageNote tone="info">
          <strong>Scanned page.</strong> Page {pageIndex + 1} is an image without a text layer, and OCR found no text on
          it (or OCR is not installed). Playback skips to the next page.
        </PageNote>
      ) : script?.source === 'ocr' ? (
        // Small, so it does not cover the page on every page of a scanned book; the full note is its tooltip.
        <p
          className="absolute top-2 right-2 z-10 rounded-full border border-metro/20 bg-metro-soft/95 px-2.5 py-1 text-xs font-medium text-metro-dark shadow-sm dark:border-night-3 dark:bg-night-2 dark:text-stone-100"
          title={`Page ${pageIndex + 1} is a scanned image, so its text was recognised by computer vision. A few words may be misread, and French phrases are detected without bold or italic hints.`}
        >
          Read with OCR
          <span className="sr-only">
            : page {pageIndex + 1} is a scanned image, so its text was recognised by computer vision. A few words may be
            misread.
          </span>
        </p>
      ) : null}
    </div>
  );
});
