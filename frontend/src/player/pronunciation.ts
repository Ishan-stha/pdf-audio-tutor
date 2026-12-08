/** Pronunciation guides in the reader's own script: "(bohN-zhoohr)" as "बोँझुर". Shown in the script panel. */
import { useEffect, useState } from 'react';
import { create } from 'zustand';
import { errorMessage, getPronunciation } from '../api';
import type { Book, PageScript } from '../types';
import { primaryLang } from './queue';
import { readJson, writeJson } from './storage';

/** 'book': as printed. Otherwise the language whose script the server writes them in. */
export type GuideScript = 'book' | 'ne';

export const GUIDE_SCRIPTS: { value: GuideScript; label: string }[] = [
  { value: 'book', label: 'As printed in the book' },
  { value: 'ne', label: 'नेपाली (Nepali, beta)' },
];

const saved = readJson<unknown>('guideScript', 'book');

export const useGuideScript = create<{ script: GuideScript }>()(() => ({
  script: GUIDE_SCRIPTS.find((g) => g.value === saved)?.value ?? 'book',
}));

export function setGuideScript(script: GuideScript): void {
  useGuideScript.setState({ script });
  writeJson('guideScript', script);
}

/** The server makes these from the French phrases, with rules for French only. */
export function hasGuideScripts(book: Book | null): boolean {
  return book !== null && primaryLang(book.target_lang) === 'fr';
}

type Guides = Readonly<Record<string, string>>;
const NONE: Guides = {};
const loaded = new Map<string, Guides>();

/** The page's guides by segment id. Empty while loading, and for guides that stay as printed. */
export function usePageGuides(book: Book | null, page: PageScript | null): { script: GuideScript; guides: Guides; error: string | null } {
  const script = useGuideScript((s) => s.script);
  const wanted = script !== 'book' && hasGuideScripts(book) && page !== null && page.segments.some((s) => s.kind === 'phonetic');
  const key = wanted ? `${book!.id}/${page.page}/${script}` : null;
  const [result, setResult] = useState<{ key: string; error: string | null } | null>(null);

  useEffect(() => {
    if (!key || loaded.has(key)) return;
    const [bookId, n, lang] = key.split('/');
    const ctrl = new AbortController();
    getPronunciation(bookId, Number(n), lang, ctrl.signal).then(
      (guides) => {
        loaded.set(key, guides);
        if (!ctrl.signal.aborted) setResult({ key, error: null });
      },
      (err: unknown) => {
        if (!ctrl.signal.aborted) setResult({ key, error: errorMessage(err) });
      },
    );
    return () => ctrl.abort();
  }, [key]);

  return {
    script,
    guides: (key && loaded.get(key)) || NONE,
    error: key && result?.key === key ? result.error : null,
  };
}
