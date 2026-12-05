import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type RefObject } from 'react';
import type { PDFDocumentProxy } from 'pdfjs-dist';
import { playFromPage, queueFor, reloadPage, viewSettled } from '../player/engine';
import { usePageScripts, usePlayer } from '../player/store';
import { pickViewPage, visibleFraction, type PageBox } from '../player/viewport';
import { Spinner } from './Icons';
import { PdfPage, type PageSize } from './PdfPage';

/** How long scrolling must pause before the page in view counts as chosen. */
const SETTLE_MS = 150;
/** Space kept between the header and a line or page scrolled into view. */
const EDGE = 12;
const FALLBACK_SIZE: PageSize = { width: 612, height: 792 };

/**
 * The part of the window where pages can be seen: below the header, above the player bar
 * and, on phones, above the script panel docked at the bottom (--panel-cover).
 */
export function visibleBand(): { top: number; bottom: number } {
  const css = getComputedStyle(document.documentElement);
  const px = (name: string) => parseFloat(css.getPropertyValue(name)) || 0;
  const top = px('--header-h');
  const bottom = window.innerHeight - px('--player-h') - px('--panel-cover');
  return { top, bottom: Math.max(top + 1, bottom) };
}

// Scrolls the user makes (wheel, touch, scroll keys, scrollbar) versus scrolls the app makes.
let lastInput = -Infinity;
let lastUserScroll = -Infinity;
const SCROLL_KEYS = new Set(['ArrowUp', 'ArrowDown', 'Home', 'End']);

function outsidePageView(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false;
  return target.closest('#script-panel, dialog, input, textarea, select, [contenteditable="true"]') !== null;
}

function smoothOr(distance: number): ScrollBehavior {
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return 'instant';
  // Gliding across many pages is slow and draws every page on the way: jump instead.
  return Math.abs(distance) > window.innerHeight * 2 ? 'instant' : 'smooth';
}

/** Scroll the window so these boxes (the highlighted line) sit a third of the way down the visible band. */
function scrollBoxesIntoView(boxes: NodeListOf<HTMLElement>): void {
  let top = Infinity;
  let bottom = -Infinity;
  boxes.forEach((b) => {
    const r = b.getBoundingClientRect();
    top = Math.min(top, r.top);
    bottom = Math.max(bottom, r.bottom);
  });
  const band = visibleBand();
  if (top >= band.top + EDGE && bottom <= band.bottom - EDGE) return;
  const delta = top - (band.top + (band.bottom - band.top) / 3);
  window.scrollBy({ top: delta, behavior: smoothOr(delta) });
}

/**
 * Scroll the window so a page's top sits just below the header. Unless `always`, a page
 * that already fills most of the view stays where it is.
 */
function scrollPageIntoView(slot: HTMLElement, always = false): void {
  const band = visibleBand();
  const r = slot.getBoundingClientRect();
  if (!always && visibleFraction({ index: 0, top: r.top, bottom: r.bottom }, band.top, band.bottom) >= 0.6) return;
  const delta = r.top - (band.top + EDGE);
  if (Math.abs(delta) < 2) return;
  window.scrollBy({ top: delta, behavior: smoothOr(delta) });
}

/** Is the line being read (or, before it is known, its page) on screen? */
function lineVisible(col: HTMLElement, page: number, band: { top: number; bottom: number }): boolean {
  const slot = col.querySelector<HTMLElement>(`[data-page="${page}"]`);
  if (!slot) return false;
  const boxes = slot.querySelectorAll<HTMLElement>('[data-current]');
  const rects = boxes.length > 0 ? Array.from(boxes, (b) => b.getBoundingClientRect()) : [slot.getBoundingClientRect()];
  return rects.some((r) => r.bottom > band.top && r.top < band.bottom);
}

function nearBoxes(col: HTMLElement): PageBox[] {
  return Array.from(col.querySelectorAll<HTMLElement>('[data-near]'), (el) => {
    const r = el.getBoundingClientRect();
    return { index: Number(el.dataset.page), top: r.top, bottom: r.bottom };
  });
}

/** Watch an element's content width. */
function useWidth(ref: RefObject<HTMLElement | null>): number {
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
  }, [ref]);
  return width;
}

/** Which pages are near the screen. Each page subscribes to its own entry, so a change redraws only the pages it affects. */
type NearPages = {
  has: (index: number) => boolean;
  update: (entries: IntersectionObserverEntry[]) => void;
  subscribe: (listener: () => void) => () => void;
};

function createNearPages(): NearPages {
  const near = new Set<number>();
  const listeners = new Set<() => void>();
  return {
    has: (index) => near.has(index),
    update: (entries) => {
      let changed = false;
      for (const e of entries) {
        const index = Number((e.target as HTMLElement).dataset.page);
        if (e.isIntersecting === near.has(index)) continue;
        if (e.isIntersecting) near.add(index);
        else near.delete(index);
        changed = true;
      }
      if (changed) listeners.forEach((l) => l());
    },
    subscribe: (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}

type SlotProps = { doc: PDFDocumentProxy; index: number; width: number; size: PageSize; nearPages: NearPages };

/**
 * One page of the column, subscribed only to its own state: the page being read re-renders
 * line by line, the other pages only when they come near or their script loads.
 */
const PageSlot = memo(function PageSlot({ doc, index, width, size, nearPages }: SlotProps) {
  const near = useSyncExternalStore(nearPages.subscribe, () => nearPages.has(index));
  const reading = usePlayer((s) => s.page === index);
  const readingScript = usePlayer((s) => (s.page === index && s.script?.page === index ? s.script : null));
  const currentId = usePlayer((s) => (s.page === index ? s.currentId : null));
  const queue = usePlayer((s) => (s.page === index ? s.queue : null));
  const error = usePlayer((s) => (s.page === index && s.scriptStatus === 'error' ? s.scriptError : null));
  const mode = usePlayer((s) => s.mode);
  const readPhonetics = usePlayer((s) => s.readPhonetics);
  // Other pages near the screen show their lines too (clickable), from the script cache.
  const cached = usePageScripts((s) => (near ? (s.byPage[index] ?? null) : null));
  const script = reading ? readingScript : cached;
  const playableIds = useMemo(() => {
    if (reading) return queue ? new Set(queue.map((q) => q.id)) : null;
    return script ? new Set(queueFor(script).map((q) => q.id)) : null;
    // mode and readPhonetics are deps because they change what queueFor() returns.
  }, [reading, queue, script, mode, readPhonetics]);
  return (
    <PdfPage
      doc={doc}
      pageIndex={index}
      width={width}
      size={size}
      near={near}
      script={script}
      currentId={currentId}
      playableIds={playableIds}
      error={error}
      onRetry={reloadPage}
      onSelect={playFromPage}
    />
  );
});

type Props = { doc: PDFDocumentProxy; pages: number };

/**
 * Every page of the book in one scrolling column, like a browser's PDF viewer (PER-36).
 * Only pages near the screen are drawn. The window scrolls; the page that fills most of
 * the screen is reported to the engine (viewSettled), and while `follow` is on the view
 * keeps the line being read on screen, turning to the next page with it.
 *
 * The column itself re-renders only when its width changes: playback updates reach the
 * pages through their own subscriptions, and scrolling is driven from store subscriptions.
 */
export const PdfScroller = memo(function PdfScroller({ doc, pages }: Props) {
  const colRef = useRef<HTMLDivElement>(null);
  const width = useWidth(colRef);
  const [baseSize, setBaseSize] = useState<PageSize | null>(null);
  const [placed, setPlaced] = useState(false);
  const nearPages = useMemo(createNearPages, []);

  // The book's usual page size (page 1's); each page corrects its own box once it loads.
  useEffect(() => {
    let cancelled = false;
    doc.getPage(1).then(
      (p) => {
        if (cancelled) return;
        const vp = p.getViewport({ scale: 1 });
        setBaseSize({ width: vp.width, height: vp.height });
      },
      () => {
        if (!cancelled) setBaseSize(FALLBACK_SIZE);
      },
    );
    return () => {
      cancelled = true;
    };
  }, [doc]);

  // Which pages are within about a screen of the view: those get drawn.
  useEffect(() => {
    const col = colRef.current;
    if (!col || !baseSize) return;
    const io = new IntersectionObserver((entries) => nearPages.update(entries), { rootMargin: '100% 0px' });
    col.querySelectorAll<HTMLElement>('[data-page]').forEach((el) => io.observe(el));
    return () => io.disconnect();
  }, [baseSize, pages, nearPages]);

  // Open the book where the reader left off.
  useLayoutEffect(() => {
    if (placed || !baseSize || width <= 0) return;
    const start = usePlayer.getState().page;
    const slot = colRef.current?.querySelector<HTMLElement>(`[data-page="${start}"]`);
    if (!slot) return;
    const top = start === 0 ? 0 : slot.getBoundingClientRect().top + window.scrollY - visibleBand().top - EDGE;
    window.scrollTo({ top: Math.max(0, top), behavior: 'instant' });
    setPlaced(true);
  }, [placed, baseSize, width]);

  // Tell scrolls the user makes apart from the app's own, and report the page in view once scrolling pauses.
  useEffect(() => {
    if (!placed) return;
    let timer: number | undefined;
    const markInput = (e: Event) => {
      if (!outsidePageView(e.target)) lastInput = performance.now();
    };
    const onKey = (e: KeyboardEvent) => {
      if (SCROLL_KEYS.has(e.key) && !outsidePageView(e.target)) lastInput = performance.now();
    };
    const onMouseDown = (e: MouseEvent) => {
      // A press on the window's own scrollbar.
      if (e.clientX >= document.documentElement.clientWidth) lastInput = performance.now();
    };
    const settle = () => {
      timer = undefined;
      const col = colRef.current;
      if (!col) return;
      const band = visibleBand();
      const { viewPage, page: reading } = usePlayer.getState();
      const chosen = pickViewPage(nearBoxes(col), viewPage, band.top, band.bottom);
      if (chosen === null) return;
      const byUser = performance.now() - lastUserScroll < SETTLE_MS + 250;
      viewSettled(chosen, byUser, lineVisible(col, reading, band));
    };
    const onScroll = () => {
      const now = performance.now();
      // Scrolling within a moment of the user's input, or continuing it (momentum), is the user's.
      if (now - lastInput < 1000 || now - lastUserScroll < 250) lastUserScroll = now;
      window.clearTimeout(timer);
      timer = window.setTimeout(settle, SETTLE_MS);
    };
    window.addEventListener('wheel', markInput, { passive: true });
    window.addEventListener('touchmove', markInput, { passive: true });
    window.addEventListener('keydown', onKey);
    window.addEventListener('mousedown', onMouseDown);
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', onScroll);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener('wheel', markInput);
      window.removeEventListener('touchmove', markInput);
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('mousedown', onMouseDown);
      window.removeEventListener('scroll', onScroll);
      window.removeEventListener('resize', onScroll);
    };
  }, [placed]);

  // Move the view with the reader: a page jump shows the page from its top (like a PDF
  // viewer); otherwise, while following, keep the current line on screen, turning the page
  // with it. Runs after React has drawn the new highlight (next animation frame).
  useEffect(() => {
    if (!placed || width <= 0) return;
    let frame = 0;
    let pendingJump: number | null = null;
    let jumpedAt = -Infinity;
    const slotOf = (page: number) => colRef.current?.querySelector<HTMLElement>(`[data-page="${page}"]`) ?? null;
    const run = () => {
      frame = 0;
      const s = usePlayer.getState();
      if (pendingJump !== null) {
        const slot = slotOf(pendingJump);
        pendingJump = null;
        jumpedAt = performance.now();
        if (slot) scrollPageIntoView(slot, true);
      }
      if (!s.follow) return;
      // Never pull the page away while the user is scrolling it.
      if (performance.now() - lastUserScroll < 200) return;
      // Let a page jump finish showing the page's top; its first line is near the top anyway.
      if (s.jump && s.jump.page === s.page && performance.now() - jumpedAt < 1000) return;
      const slot = slotOf(s.page);
      if (!slot) return;
      const boxes = slot.querySelectorAll<HTMLElement>('[data-current]');
      if (boxes.length > 0) scrollBoxesIntoView(boxes);
      else scrollPageIntoView(slot);
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(run);
    };
    const unsubscribe = usePlayer.subscribe((s, prev) => {
      if (s.jump && s.jump !== prev.jump) {
        pendingJump = s.jump.page;
        schedule();
      }
      if (s.follow !== prev.follow || s.page !== prev.page || s.currentId !== prev.currentId || s.script !== prev.script) {
        schedule();
      }
    });
    schedule(); // on opening the book, and when the width changes
    return () => {
      unsubscribe();
      cancelAnimationFrame(frame);
    };
  }, [placed, width]);

  return (
    <div ref={colRef} className="flex flex-col gap-4">
      {!baseSize && (
        <div className="flex h-[60vh] items-center justify-center gap-2 rounded-sm bg-white text-stone-500 shadow-sm dark:bg-night-2">
          <Spinner /> Loading PDF…
        </div>
      )}
      {baseSize &&
        Array.from({ length: pages }, (_, index) => (
          <PageSlot key={index} doc={doc} index={index} width={width} size={baseSize} nearPages={nearPages} />
        ))}
    </div>
  );
});
