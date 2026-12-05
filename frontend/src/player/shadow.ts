/**
 * Shadowing (Linear PER-35): hear a target-language line, then repeat it aloud in a pause
 * sized to the line, optionally several times before moving on. Base-language lines
 * (explanations, translations) play normally.
 *
 * Pure rules only (no imports), so scripts/check-logic.ts can test them.
 */

export const SHADOW_TIMES = [0, 1, 2, 3] as const;
/** How many times each target-language line plays, each followed by a pause. 0 = off. */
export type ShadowTimes = (typeof SHADOW_TIMES)[number];

const MIN_PAUSE_MS = 1500;
const MAX_PAUSE_MS = 15000;

export function isShadowTimes(n: unknown): n is ShadowTimes {
  return SHADOW_TIMES.includes(n as ShadowTimes);
}

/** Lines the learner repeats: spoken text in the language being learned. */
export function isShadowLine(seg: { kind: string; lang: string }, targetLang: string): boolean {
  const code = (l: string) => l.split('-')[0].toLowerCase();
  return seg.kind === 'text' && code(seg.lang) === code(targetLang);
}

/**
 * Time to repeat a line that took `spokenMs` to hear: about as long again (saying it is a bit
 * slower than hearing it), plus a moment to start. Speed is already in `spokenMs`.
 */
export function shadowPauseMs(spokenMs: number): number {
  const ms = Number.isFinite(spokenMs) && spokenMs > 0 ? spokenMs * 1.1 + 700 : MIN_PAUSE_MS;
  return Math.round(Math.min(MAX_PAUSE_MS, Math.max(MIN_PAUSE_MS, ms)));
}

/**
 * What to do after one play of a line. `playsDone` counts the play that just ended.
 * Returns null when shadowing does not apply (off, or not a target-language line).
 */
export function shadowStep(
  times: ShadowTimes,
  isLine: boolean,
  playsDone: number,
  spokenMs: number,
): { again: boolean; pauseMs: number } | null {
  if (!times || !isLine) return null;
  return { again: playsDone < times, pauseMs: shadowPauseMs(spokenMs) };
}
