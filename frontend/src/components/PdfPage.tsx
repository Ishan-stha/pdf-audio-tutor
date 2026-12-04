import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { PDFDocumentProxy, PDFPageProxy, RenderTask } from 'pdfjs-dist';
import type { PageScript } from '../types';
import { AlertIcon, Spinner } from './Icons';
import { SegmentOverlay } from './SegmentOverlay';

type Props = {
  doc: PDFDocumentProxy;
  /** 0-based */
  pageIndex: number;
  script: PageScript | null;
  currentId: string | null;
  playableIds: ReadonlySet<string>;
  onSelect: (segmentId: string) => void;
};

/** Watch an element's content width. */
function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setWidth(el.clientWidth);
    let frame = 0;
    const ro = new ResizeObserver(() => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => setWidth(el.clientWidth));
    });
    ro.observe(el);
    return () => {
      cancelAnimationFrame(frame);
      ro.disconnect();
    };
  }, []);
  return [ref, width] as const;
}

/** Scroll the window so the highlighted boxes are visible between the header and the player bar. */
function scrollHighlightIntoView(container: HTMLElement) {
  const boxes = container.querySelectorAll<HTMLElement>('[data-current]');
  if (boxes.length === 0) return;
  let top = Infinity;
  let bottom = -Infinity;
  boxes.forEach((b) => {
    const r = b.getBoundingClientRect();
    top = Math.min(top, r.top);
    bottom = Math.max(bottom, r.bottom);
  });
  const css = getComputedStyle(document.documentElement);
  const headerH = parseFloat(css.getPropertyValue('--header-h')) || 0;
  const playerH = parseFloat(css.getPropertyValue('--player-h')) || 0;
  const viewTop = headerH + 12;
  const viewBottom = window.innerHeight - playerH - 12;
  if (top >= viewTop && bottom <= viewBottom) return;
  const target = viewTop + (viewBottom - viewTop) / 3;
  const smooth = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  window.scrollBy({ top: top - target, behavior: smooth ? 'smooth' : 'auto' });
}

/** One PDF page drawn with pdf.js, fitted to the available width and crisp on HiDPI screens. */
export function PdfPage({ doc, pageIndex, script, currentId, playableIds, onSelect }: Props) {
  const [wrapRef, width] = useWidth<HTMLDivElement>();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const pageBoxRef = useRef<HTMLDivElement>(null);
  const [page, setPage] = useState<PDFPageProxy | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);
  const [rendered, setRendered] = useState<{ page: number; width: number } | null>(null);

  // Load the page object.
  useEffect(() => {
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
  }, [doc, pageIndex]);

  const base = useMemo(() => page?.getViewport({ scale: 1 }) ?? null, [page]);
  const scale = base && width > 0 ? width / base.width : 0;
  const cssHeight = base ? base.height * scale : 0;

  // Render off-screen, then copy, so resizing never flashes a blank page.
  useEffect(() => {
    if (!page || !base || width <= 0 || page.pageNumber !== pageIndex + 1) return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 3);
    const viewport = page.getViewport({ scale: scale * dpr });
    const buffer = document.createElement('canvas');
    buffer.width = Math.floor(viewport.width);
    buffer.height = Math.floor(viewport.height);
    let task: RenderTask | null = page.render({ canvas: buffer, viewport });
    let cancelled = false;
    task.promise.then(
      () => {
        task = null;
        if (cancelled) return;
        canvas.width = buffer.width;
        canvas.height = buffer.height;
        canvas.getContext('2d')?.drawImage(buffer, 0, 0);
        setRendered({ page: pageIndex, width });
      },
      (err: unknown) => {
        task = null;
        if (cancelled || (err instanceof Error && err.name === 'RenderingCancelledException')) return;
        setPageError('Could not draw this page.');
      },
    );
    return () => {
      cancelled = true;
      task?.cancel();
    };
  }, [page, base, width, scale, pageIndex]);

  const ready = rendered?.page === pageIndex;
  const scriptMatches = script !== null && script.page === pageIndex;

  // Keep the highlighted line in view.
  useEffect(() => {
    if (!ready || !currentId || !pageBoxRef.current) return;
    scrollHighlightIntoView(pageBoxRef.current);
  }, [currentId, ready, scale]);

  return (
    <div ref={wrapRef} className="w-full">
      <div
        ref={pageBoxRef}
        className="relative mx-auto overflow-hidden rounded-sm bg-white shadow-[0_1px_3px_rgb(0_0_0/0.12),0_8px_24px_rgb(0_0_0/0.06)]"
        style={{ width: width || '100%', height: cssHeight || undefined, minHeight: cssHeight ? undefined : '60vh' }}
      >
        <canvas
          ref={canvasRef}
          className={`block h-full w-full transition-opacity duration-200 ${ready ? 'opacity-100' : 'opacity-30'}`}
          role="img"
          aria-label={`Page ${pageIndex + 1}`}
        />
        {ready && scriptMatches && scale > 0 && (
          <SegmentOverlay
            segments={script.segments}
            scale={scale}
            currentId={currentId}
            playable={playableIds}
            onSelect={onSelect}
          />
        )}
        {!ready && !pageError && (
          <div className="absolute inset-0 flex items-center justify-center text-metro">
            <Spinner size={28} />
            <span className="sr-only">Drawing page…</span>
          </div>
        )}
        {pageError && (
          <div role="alert" className="absolute inset-0 flex items-center justify-center gap-2 p-6 text-center text-red-800">
            <AlertIcon size={18} />
            {pageError}
          </div>
        )}
      </div>
    </div>
  );
}
