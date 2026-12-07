/**
 * Which PDF page the reader is looking at, in the continuous-scroll view (Linear PER-36).
 *
 * Pure rules only (no imports), so scripts/check-logic.ts can test them.
 */

/** A page's vertical extent on screen, in CSS pixels (getBoundingClientRect top/bottom). */
export type PageBox = { index: number; top: number; bottom: number };

/**
 * How much of the visible band [bandTop, bandBottom] this page fills: its visible height
 * divided by the band height, or by its own height when it is shorter than the band
 * (so a small page that is fully on screen counts as fully visible).
 */
export function visibleFraction(box: PageBox, bandTop: number, bandBottom: number): number {
  const visible = Math.min(box.bottom, bandBottom) - Math.max(box.top, bandTop);
  const room = Math.min(box.bottom - box.top, bandBottom - bandTop);
  return visible > 0 && room > 0 ? Math.min(1, visible / room) : 0;
}

/**
 * The page that fills most of the screen. Ties go to the earlier page. The current page is
 * kept unless another one is clearly more visible, so the choice does not flicker between
 * two pages that share the screen, and a page the user jumped to stays chosen even when the
 * document cannot scroll far enough to put it at the top (the last pages).
 * Returns null when no page is visible.
 */
export function pickViewPage(
  boxes: readonly PageBox[],
  current: number | null,
  bandTop: number,
  bandBottom: number,
  margin = 0.05,
): number | null {
  let best: number | null = null;
  let bestFraction = 0;
  let currentFraction = 0;
  for (const box of [...boxes].sort((a, b) => a.index - b.index)) {
    const f = visibleFraction(box, bandTop, bandBottom);
    if (box.index === current) currentFraction = f;
    if (f > bestFraction + 1e-9) {
      best = box.index;
      bestFraction = f;
    }
  }
  if (best === null) return null;
  if (current !== null && currentFraction > 0 && bestFraction <= currentFraction + margin) return current;
  return best;
}
