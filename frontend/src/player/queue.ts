/**
 * Pure helpers for the playback engine: which segments to read, and how to cut
 * long text into chunks the browser will speak without cutting off.
 * No DOM access here so it can be checked with plain Node (scripts/check-logic.ts).
 */
import type { ReadingMode, Segment } from '../types';

export type QueueOptions = {
  mode: ReadingMode;
  baseLang: string;
  targetLang: string;
  readPhonetics: boolean;
};

/** 'fr-FR' / 'FR' / 'fr_CA' -> 'fr' */
export function primaryLang(code: string): string {
  return code.trim().toLowerCase().split(/[-_]/)[0] ?? '';
}

/** Is this segment ever spoken under these options? */
export function isPlayable(seg: Segment, opts: QueueOptions): boolean {
  if (seg.kind === 'speaker') return false;
  if (seg.kind === 'phonetic' && !opts.readPhonetics) return false;
  if (!seg.text.trim()) return false;
  const lang = primaryLang(seg.lang);
  if (opts.mode === 'target' && lang !== primaryLang(opts.targetLang)) return false;
  if (opts.mode === 'base' && lang !== primaryLang(opts.baseLang)) return false;
  return true;
}

/** The segments of one page that will be read, in order. */
export function buildQueue(segments: readonly Segment[], opts: QueueOptions): Segment[] {
  return segments.filter((s) => isPlayable(s, opts));
}

/**
 * The queue item to start from when the user picks `segmentId` (which may be a
 * skipped segment such as a speaker label): that segment, or the next playable one.
 */
export function startIndexFor(segments: readonly Segment[], queue: readonly Segment[], segmentId: string): number {
  const qi = queue.findIndex((s) => s.id === segmentId);
  if (qi >= 0) return qi;
  const order = segments.findIndex((s) => s.id === segmentId);
  if (order < 0) return -1;
  const ids = new Set(queue.map((s) => s.id));
  for (let i = order + 1; i < segments.length; i++) {
    const seg = segments[i];
    if (seg && ids.has(seg.id)) return queue.findIndex((q) => q.id === seg.id);
  }
  return -1;
}

export const MAX_CHUNK = 180;

function splitHard(text: string, max: number): string[] {
  const out: string[] = [];
  let rest = text.trim();
  while (rest.length > max) {
    let cut = rest.lastIndexOf(' ', max);
    if (cut < max * 0.4) cut = max; // no reasonable space: hard cut
    out.push(rest.slice(0, cut).trim());
    rest = rest.slice(cut).trim();
  }
  if (rest) out.push(rest);
  return out;
}

/** Split on boundary punctuation, keeping the punctuation with the left piece. */
function splitAfter(text: string, pattern: RegExp): string[] {
  return text
    .split(pattern)
    .map((p) => p.trim())
    .filter(Boolean);
}

/** Greedily join pieces with a space while staying within max. */
function pack(pieces: string[], max: number): string[] {
  const out: string[] = [];
  let current = '';
  for (const piece of pieces) {
    if (!current) current = piece;
    else if (current.length + 1 + piece.length <= max) current += ' ' + piece;
    else {
      out.push(current);
      current = piece;
    }
  }
  if (current) out.push(current);
  return out;
}

/**
 * Cut text into chunks of at most `max` characters, preferring sentence
 * boundaries, then commas/semicolons, then spaces. Chrome stops speaking a
 * single utterance after ~15 s, so long segments are spoken chunk by chunk.
 */
export function chunkText(text: string, max: number = MAX_CHUNK): string[] {
  const clean = text.replace(/\s+/g, ' ').trim();
  if (!clean) return [];
  if (clean.length <= max) return [clean];

  const sentences = splitAfter(clean, /(?<=[.!?…»"])\s+/);
  const pieces: string[] = [];
  for (const sentence of sentences) {
    if (sentence.length <= max) {
      pieces.push(sentence);
      continue;
    }
    for (const clause of splitAfter(sentence, /(?<=[,;:—–])\s+/)) {
      if (clause.length <= max) pieces.push(clause);
      else pieces.push(...splitHard(clause, max));
    }
  }
  return pack(pieces, max);
}
