/**
 * Which lines of the script panel form a phrase card: a phrase, its pronunciation guide and its meaning.
 * No DOM access here so it can be checked with plain Node (scripts/check-logic.ts).
 */
import type { Segment } from '../types';
import { primaryLang } from './queue.ts';

/** 'mark': a gender note printed after the phrase, such as "m", "f, pl" or the "(e)" of "grand(e)" */
export type CardRole = 'phrase' | 'mark' | 'guide' | 'meaning';

export type CardLine = { seg: Segment; role: CardRole };

export type ScriptItem = { type: 'line'; seg: Segment } | { type: 'card'; lines: CardLine[] };

// Same marks as GENDER_MARK in backend/app/parse.py.
const GENDER_MARK = /^\W*(?:m|f|mpl|fpl|pl|e)(?:\W+(?:m|f|pl))?\W*$/;

function withRoles(segs: readonly Segment[]): CardLine[] {
  const guideAt = segs.findIndex((s) => s.kind === 'phonetic');
  const phraseLang = primaryLang(segs[0]?.lang ?? '');
  return segs.map((seg, i) => {
    if (seg.kind === 'phonetic') return { seg, role: 'guide' };
    // Without a guide to mark the border, the change of language does.
    const beforeMeaning = guideAt >= 0 ? i < guideAt : primaryLang(seg.lang) === phraseLang;
    if (i > 0 && (beforeMeaning || i === 1) && GENDER_MARK.test(seg.text)) return { seg, role: 'mark' };
    return { seg, role: beforeMeaning ? 'phrase' : 'meaning' };
  });
}

/** The page's segments in the same order, with neighbours of one group put together in a card. */
export function groupSegments(segments: readonly Segment[]): ScriptItem[] {
  const items: ScriptItem[] = [];
  for (let i = 0; i < segments.length; ) {
    const group = segments[i]!.group ?? null; // an older server does not send it
    let end = i + 1;
    while (group !== null && end < segments.length && segments[end]!.group === group) end++;
    // A card around one line would join nothing, so that stays a normal line.
    if (end - i === 1) items.push({ type: 'line', seg: segments[i]! });
    else items.push({ type: 'card', lines: withRoles(segments.slice(i, end)) });
    i = end;
  }
  return items;
}
