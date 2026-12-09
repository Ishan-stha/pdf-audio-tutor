/**
 * Pure rules for neural (Piper) voices: which voice reads a line, saved settings,
 * a small LRU map for preloaded audio, and the export dialog's page range.
 * No DOM access, so scripts/check-logic.ts can run it in Node.
 *
 * pickNeuralVoice mirrors pick_voice in backend/app/export.py, so an exported MP3
 * uses the same voices as the player. Keep them in sync.
 */
import type { Gender, Segment } from '../types';
import { chunkText, primaryLang } from './queue.ts';

export type SpeechEngineKind = 'browser' | 'neural';

/** The user's Piper voices for one language. null = the catalog's default. */
export type NeuralLangPrefs = { f: string | null; m: string | null; narrator: Gender };

export type NeuralSettings = {
  engine: SpeechEngineKind;
  /** language code -> voices */
  voices: Record<string, NeuralLangPrefs>;
};

export type InstallInfo = {
  state: 'idle' | 'downloading' | 'error' | 'installed';
  received: number;
  total: number;
  error: string | null;
};

/** One voice from GET /api/tts/voices. */
export type TtsVoice = {
  id: string;
  name: string;
  lang: string;
  gender: Gender;
  quality: string;
  license: string;
  source: string;
  size_bytes: number;
  default: boolean;
  installed: boolean;
  install: InstallInfo;
};

export type TtsCatalog = {
  engine: { name: string; available: boolean; version: string | null; reason: string | null };
  max_text: number;
  voices: TtsVoice[];
};

export const DEFAULT_LANG_PREFS: NeuralLangPrefs = { f: null, m: null, narrator: 'f' };
export const DEFAULT_NEURAL_SETTINGS: NeuralSettings = { engine: 'browser', voices: {} };

/** Settings from localStorage, with anything malformed dropped. */
export function cleanNeuralSettings(raw: unknown): NeuralSettings {
  const r = (raw && typeof raw === 'object' ? raw : {}) as Record<string, unknown>;
  const voices: Record<string, NeuralLangPrefs> = {};
  if (r.voices && typeof r.voices === 'object') {
    for (const [lang, p] of Object.entries(r.voices as Record<string, unknown>)) {
      if (!p || typeof p !== 'object' || !lang.trim()) continue;
      const q = p as Record<string, unknown>;
      voices[primaryLang(lang)] = {
        f: typeof q.f === 'string' ? q.f : null,
        m: typeof q.m === 'string' ? q.m : null,
        narrator: q.narrator === 'm' ? 'm' : 'f',
      };
    }
  }
  return { engine: r.engine === 'neural' ? 'neural' : 'browser', voices };
}

export function langPrefs(settings: NeuralSettings, lang: string): NeuralLangPrefs {
  return settings.voices[primaryLang(lang)] ?? DEFAULT_LANG_PREFS;
}

export function defaultNeuralVoice(voices: readonly TtsVoice[], lang: string, gender: Gender): TtsVoice | null {
  const code = primaryLang(lang);
  return voices.find((v) => v.lang === code && v.gender === gender && v.default) ?? null;
}

export function otherGender(g: Gender): Gender {
  return g === 'f' ? 'm' : 'f';
}

/**
 * The Piper voice for a line: the dialogue character's gender, or the narrator's
 * gender for lines without a character. A character whose gender is unknown gets
 * the other gender than the narrator, so they never sound like the narrator. The
 * user's choice when it is a voice of this language, else the default; null when
 * no Piper voice speaks the language. Same rule as pick_voice in export.py.
 */
export function pickNeuralVoice(
  lang: string,
  gender: Gender | null,
  prefs: Record<string, NeuralLangPrefs>,
  voices: readonly TtsVoice[],
  character = false,
): TtsVoice | null {
  const code = primaryLang(lang);
  const p = prefs[code] ?? DEFAULT_LANG_PREFS;
  const g: Gender = gender ?? (character ? otherGender(p.narrator) : p.narrator);
  const chosenId = g === 'f' ? p.f : p.m;
  const chosen = chosenId ? voices.find((v) => v.id === chosenId) : undefined;
  if (chosen && chosen.lang === code) return chosen;
  return defaultNeuralVoice(voices, code, g) ?? defaultNeuralVoice(voices, code, g === 'f' ? 'm' : 'f');
}

/** Languages that have at least one Piper voice. */
export function neuralLanguages(voices: readonly TtsVoice[]): string[] {
  return [...new Set(voices.map((v) => v.lang))];
}

/**
 * Text pieces to request for one segment. A whole segment is one request (so the
 * export finds it in the server's cache); only text beyond the server's limit is cut.
 */
export function neuralParts(text: string, maxText: number): string[] {
  const clean = text.replace(/\s+/g, ' ').trim();
  if (!clean) return [];
  return clean.length <= maxText ? [clean] : chunkText(clean, maxText);
}

/** Key for preloaded audio. */
export function audioKey(voiceId: string, text: string): string {
  return `${voiceId}\u0000${text.replace(/\s+/g, ' ').trim()}`;
}

/** The segments to preload while `currentId` plays: the next `count` in the queue. */
export function upcoming(queue: readonly Segment[], currentId: string | null, count: number): Segment[] {
  const idx = queue.findIndex((s) => s.id === currentId);
  return queue.slice(idx + 1, idx + 1 + count);
}

/** A Map that forgets its least recently used entries beyond `max`. */
export class LruMap<V> {
  private readonly map = new Map<string, V>();
  private readonly max: number;
  private readonly onEvict: (value: V, key: string) => void;

  constructor(max: number, onEvict: (value: V, key: string) => void = () => undefined) {
    this.max = max;
    this.onEvict = onEvict;
  }

  get size(): number {
    return this.map.size;
  }

  get(key: string): V | undefined {
    const v = this.map.get(key);
    if (v !== undefined) {
      this.map.delete(key);
      this.map.set(key, v);
    }
    return v;
  }

  has(key: string): boolean {
    return this.map.has(key);
  }

  set(key: string, value: V): void {
    this.map.delete(key);
    this.map.set(key, value);
    while (this.map.size > this.max) {
      const oldest = this.map.keys().next().value as string;
      const v = this.map.get(oldest) as V;
      this.map.delete(oldest);
      this.onEvict(v, oldest);
    }
  }

  delete(key: string): void {
    this.map.delete(key);
  }

  keys(): string[] {
    return [...this.map.keys()];
  }

  clear(): void {
    for (const [k, v] of this.map) this.onEvict(v, k);
    this.map.clear();
  }
}

export type PageRange = { first: number; last: number } | { error: string };

/** Check the export dialog's page fields (1-based, inclusive). */
export function parsePageRange(first: string, last: string, pages: number, maxPages: number): PageRange {
  const a = Number(first.trim());
  const b = Number(last.trim());
  if (!Number.isInteger(a) || !Number.isInteger(b)) return { error: 'Enter whole page numbers.' };
  if (a < 1 || b < 1) return { error: 'Pages start at 1.' };
  if (a > b) return { error: 'The first page must not be after the last page.' };
  if (b > pages) return { error: `The book has ${pages} pages.` };
  if (b - a + 1 > maxPages) return { error: `Export at most ${maxPages} pages at a time.` };
  return { first: a, last: b };
}

/** File name from a Content-Disposition header (prefers the UTF-8 form). */
export function filenameFromDisposition(header: string | null, fallback: string): string {
  if (!header) return fallback;
  const star = /filename\*=UTF-8''([^;]+)/i.exec(header);
  if (star?.[1]) {
    try {
      return decodeURIComponent(star[1].trim());
    } catch {
      // fall through to the plain form
    }
  }
  const plain = /filename="([^"]+)"/i.exec(header);
  return plain?.[1] ?? fallback;
}

/** "63 MB" */
export function formatMB(bytes: number): string {
  return `${Math.round(bytes / 1_000_000)} MB`;
}
