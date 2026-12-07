/**
 * Player state (Zustand). Components read from here; all behaviour lives in
 * engine.ts, which is the only place that writes playback state.
 */
import { create } from 'zustand';
import type { Book, PageScript, ReadingMode, Segment } from '../types';
import { isShadowTimes, type ShadowTimes } from './shadow';
import { readJson, writeJson } from './storage';

export const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 2] as const;

export type NoticeTone = 'info' | 'warn' | 'error';
export type Notice = { id: number; key: string; text: string; tone: NoticeTone };

export type VoiceSettings = {
  /** language code -> voiceURI chosen by the user */
  defaults: Record<string, string>;
  /** voiceURI overrides for dialogue in the book's target language */
  targetMale: string | null;
  targetFemale: string | null;
};

export type Prefs = {
  speed: number;
  repeat: boolean;
  mode: ReadingMode;
  readPhonetics: boolean;
  /** shadowing: times each target-language line plays, each followed by a pause (0 = off) */
  shadow: ShadowTimes;
};

export type ScriptStatus = 'idle' | 'loading' | 'ready' | 'error';

export type PlayerState = Prefs & {
  book: Book | null;
  /** 0-based page index */
  page: number;
  script: PageScript | null;
  scriptStatus: ScriptStatus;
  scriptError: string | null;
  /** Segments of the current page that will be read, in order. */
  queue: Segment[];
  currentId: string | null;
  playing: boolean;
  ttsAvailable: boolean;
  voices: SpeechSynthesisVoice[];
  voiceSettings: VoiceSettings;
  notices: Notice[];
  /** true during a shadowing pause: the learner's turn to repeat the line */
  shadowTurn: boolean;
  /** 0-based page that fills most of the screen in the scrolling page view */
  viewPage: number;
  /**
   * true while the view keeps the line being read on screen. Set false when the user
   * scrolls away from it (or scrolls to another page while paused); play, line and page
   * navigation and "Back to current line" set it true again.
   */
  follow: boolean;
  /** The last page jump (page buttons, page number, PageUp/PageDown): the view puts that page's top at the top. */
  jump: { page: number; seq: number } | null;
};

const DEFAULT_PREFS: Prefs = { speed: 1, repeat: false, mode: 'all', readPhonetics: false, shadow: 0 };

function loadPrefs(): Prefs {
  const saved = readJson<Partial<Prefs>>('prefs', {});
  return {
    speed: SPEEDS.includes(saved.speed as (typeof SPEEDS)[number]) ? (saved.speed as number) : DEFAULT_PREFS.speed,
    repeat: typeof saved.repeat === 'boolean' ? saved.repeat : DEFAULT_PREFS.repeat,
    mode: saved.mode === 'target' || saved.mode === 'base' || saved.mode === 'all' ? saved.mode : DEFAULT_PREFS.mode,
    readPhonetics: typeof saved.readPhonetics === 'boolean' ? saved.readPhonetics : DEFAULT_PREFS.readPhonetics,
    shadow: isShadowTimes(saved.shadow) ? saved.shadow : DEFAULT_PREFS.shadow,
  };
}

function loadVoiceSettings(): VoiceSettings {
  const saved = readJson<Partial<VoiceSettings>>('voices', {});
  return {
    defaults: saved.defaults && typeof saved.defaults === 'object' ? saved.defaults : {},
    targetMale: typeof saved.targetMale === 'string' ? saved.targetMale : null,
    targetFemale: typeof saved.targetFemale === 'string' ? saved.targetFemale : null,
  };
}

export const usePlayer = create<PlayerState>()(() => ({
  ...loadPrefs(),
  book: null,
  page: 0,
  script: null,
  scriptStatus: 'idle',
  scriptError: null,
  queue: [],
  currentId: null,
  playing: false,
  ttsAvailable: typeof window !== 'undefined' && 'speechSynthesis' in window && 'SpeechSynthesisUtterance' in window,
  voices: [],
  voiceSettings: loadVoiceSettings(),
  notices: [],
  shadowTurn: false,
  viewPage: 0,
  follow: true,
  jump: null,
}));

/**
 * Scripts of the open book's pages that have finished loading, by 0-based page. Lets the
 * page view and the script panel show pages other than the one being read.
 */
export const usePageScripts = create<{ byPage: Record<number, PageScript> }>()(() => ({ byPage: {} }));

// Persist preferences and voice settings whenever they change.
usePlayer.subscribe((state, prev) => {
  if (
    state.speed !== prev.speed ||
    state.repeat !== prev.repeat ||
    state.shadow !== prev.shadow ||
    state.mode !== prev.mode ||
    state.readPhonetics !== prev.readPhonetics
  ) {
    const prefs: Prefs = {
      speed: state.speed,
      repeat: state.repeat,
      mode: state.mode,
      readPhonetics: state.readPhonetics,
      shadow: state.shadow,
    };
    writeJson('prefs', prefs);
  }
  if (state.voiceSettings !== prev.voiceSettings) writeJson('voices', state.voiceSettings);
});

let noticeId = 0;
const timers = new Map<number, number>();

/**
 * Show a non-blocking message. Notices with the same key replace each other.
 * Info notices fade after a few seconds; warnings and errors stay until dismissed.
 */
export function pushNotice(text: string, tone: NoticeTone = 'info', key: string = text): void {
  const id = ++noticeId;
  usePlayer.setState((s) => ({
    notices: [...s.notices.filter((n) => n.key !== key), { id, key, text, tone }].slice(-4),
  }));
  if (tone === 'info') {
    timers.set(
      id,
      window.setTimeout(() => dismissNotice(id), 5000),
    );
  }
}

export function dismissNotice(id: number): void {
  const t = timers.get(id);
  if (t !== undefined) {
    window.clearTimeout(t);
    timers.delete(id);
  }
  usePlayer.setState((s) => ({ notices: s.notices.filter((n) => n.id !== id) }));
}

/** The segment being read (or about to be read). */
export function useCurrentSegment(): Segment | null {
  return usePlayer((s) => s.queue.find((q) => q.id === s.currentId) ?? null);
}
