/**
 * Playback engine: reads the current page's segments aloud with the Web Speech
 * API, one utterance chunk at a time, and moves through pages on its own.
 *
 * Rules that keep it robust:
 * - Every start/stop bumps `generation`. Callbacks from utterances started
 *   under an older generation are ignored, so the `onend` fired by
 *   speechSynthesis.cancel() can never advance the queue.
 * - Pause is cancel() + remember the segment; resume restarts that segment
 *   (speechSynthesis.pause() is unreliable across browsers).
 * - Long segments are split into <= 180 character chunks (Chrome cuts off
 *   utterances after ~15 seconds).
 */
import { errorMessage, getPageScript } from '../api';
import type { Book, Gender, PageScript, Segment } from '../types';
import { buildQueue, chunkText, primaryLang, startIndexFor, type QueueOptions } from './queue';
import { effectiveGender, useSpeakers } from './speakers';
import { loadPosition, savePosition } from './storage';
import { pushNotice, SPEEDS, usePlayer, type VoiceSettings } from './store';
import { bestVoice, findVoice, langTag, languageName, SpeakerVoiceMap, voicesFor, type VoicePick } from './voices';

const get = usePlayer.getState;
const set = usePlayer.setState;

const synth: SpeechSynthesis | null =
  typeof window !== 'undefined' && 'speechSynthesis' in window ? window.speechSynthesis : null;

/** Bumped whenever speech starts or stops; stale callbacks compare against it. */
let generation = 0;
/** Bumped for every page load; stale page loads are dropped. */
let pageLoadId = 0;
/** Keeps the live utterance referenced: Chrome may skip `onend` for garbage-collected ones. */
let liveUtterance: SpeechSynthesisUtterance | null = null;
let pendingTimer: number | undefined;

/** Page scripts of the open book, by 0-based page index. */
const scriptCache = new Map<number, Promise<PageScript>>();
const speakerVoices = new SpeakerVoiceMap<SpeechSynthesisVoice>();
const warnedLangs = new Set<string>();

/** Pause between segments, so lines do not run into each other. */
const SEGMENT_GAP_MS = 120;
/** How long the "skipping this page" notice is visible before moving on. */
const SKIP_DELAY_MS = 1200;

// ---------------------------------------------------------------- voices

let voicesReady: Promise<void> | null = null;

/** Load the voice list (it arrives asynchronously in most browsers). Call once at startup. */
export function initVoices(): Promise<void> {
  if (voicesReady) return voicesReady;
  if (!synth) {
    voicesReady = Promise.resolve();
    return voicesReady;
  }
  const s = synth;
  const update = () => {
    const voices = s.getVoices();
    if (voices.length > 0) set({ voices });
    return voices.length > 0;
  };
  s.addEventListener('voiceschanged', () => {
    update();
    speakerVoices.clear();
  });
  voicesReady = new Promise<void>((resolve) => {
    if (update()) {
      resolve();
      return;
    }
    const onChange = () => {
      if (update()) {
        s.removeEventListener('voiceschanged', onChange);
        resolve();
      }
    };
    s.addEventListener('voiceschanged', onChange);
    // Some browsers never fire voiceschanged; don't wait forever.
    window.setTimeout(() => {
      update();
      resolve();
    }, 2000);
  });
  return voicesReady;
}

function defaultVoiceFor(lang: string): SpeechSynthesisVoice | null {
  const { voices, voiceSettings } = get();
  return bestVoice(voices, lang, voiceSettings.defaults[primaryLang(lang)]);
}

function warnIfMissing(lang: string): void {
  const code = primaryLang(lang);
  const { voices } = get();
  if (warnedLangs.has(code)) return;
  if (voices.length === 0) {
    warnedLangs.add(code);
    pushNotice(
      'No speech voices were found in this browser. Try Microsoft Edge or Google Chrome, or install voices in your system speech settings.',
      'warn',
      'no-voices',
    );
    return;
  }
  if (voicesFor(voices, code).length > 0) return;
  warnedLangs.add(code);
  const name = languageName(code);
  pushNotice(
    `No ${name} voice installed, so ${name} lines may sound wrong. On Windows add ${name} in Settings > Time & language > Speech, or use Microsoft Edge for natural voices.`,
    'warn',
    `missing-voice-${code}`,
  );
}

function genderFor(seg: Segment): Gender | null {
  const name = seg.speaker?.trim().toLowerCase();
  const detected =
    seg.gender ?? (name ? (get().script?.speakers.find((s) => s.name.trim().toLowerCase() === name)?.gender ?? null) : null);
  // The user's correction in the Speakers panel wins over the parser's guess.
  return effectiveGender(seg.speaker, detected);
}

// A corrected gender needs a new voice for that character: forget the old picks.
useSpeakers.subscribe((s, prev) => {
  if (s.overrides !== prev.overrides) speakerVoices.clear();
});

function voiceFor(seg: Segment): VoicePick<SpeechSynthesisVoice> {
  const { voices, voiceSettings, book } = get();
  const lang = primaryLang(seg.lang);
  const def = defaultVoiceFor(lang);
  if (!seg.speaker) return { voice: def, pitch: 1 };
  const gender = genderFor(seg);
  let override: SpeechSynthesisVoice | null = null;
  if (book && lang === primaryLang(book.target_lang)) {
    if (gender === 'm') override = findVoice(voices, voiceSettings.targetMale);
    if (gender === 'f') override = findVoice(voices, voiceSettings.targetFemale);
  }
  return speakerVoices.pick(seg.speaker, gender, lang, { voices, defaultVoice: def, override });
}

// ---------------------------------------------------------------- page scripts

function queueOptions(): QueueOptions {
  const { mode, readPhonetics, book } = get();
  return { mode, readPhonetics, baseLang: book?.base_lang ?? 'en', targetLang: book?.target_lang ?? 'fr' };
}

function fetchScript(book: Book, page: number): Promise<PageScript> {
  let p = scriptCache.get(page);
  if (!p) {
    p = getPageScript(book.id, page);
    scriptCache.set(page, p);
    // Failed loads are not cached, so a retry can succeed.
    p.catch(() => {
      if (scriptCache.get(page) === p) scriptCache.delete(page);
    });
  }
  return p;
}

function prefetch(page: number): void {
  const { book } = get();
  if (!book || page < 0 || page >= book.pages) return;
  fetchScript(book, page).catch(() => undefined);
}

function persistPosition(): void {
  const { book, page, currentId } = get();
  if (book) savePosition(book.id, { page, segmentId: currentId });
}

// ---------------------------------------------------------------- speech

/** Stop any speech and invalidate pending callbacks. Does not change `playing`. */
function silence(): void {
  generation++;
  if (pendingTimer !== undefined) {
    window.clearTimeout(pendingTimer);
    pendingTimer = undefined;
  }
  liveUtterance = null;
  synth?.cancel();
}

/** Speak the current segment from its beginning. */
function speakCurrent(delay = SEGMENT_GAP_MS): void {
  silence();
  const myGen = generation;
  const state = get();
  const seg = state.queue.find((s) => s.id === state.currentId);
  if (!seg) {
    set({ playing: false });
    return;
  }
  persistPosition();
  if (!synth) {
    set({ playing: false });
    pushNotice(
      'Speech is not available in this browser. Try Microsoft Edge or Google Chrome.',
      'error',
      'no-tts',
    );
    return;
  }
  const s = synth;
  warnIfMissing(seg.lang);
  const chunks = chunkText(seg.text);
  const pick = voiceFor(seg);
  let index = 0;

  const speakNext = () => {
    if (myGen !== generation) return;
    const text = chunks[index++];
    if (text === undefined) {
      onSegmentDone(myGen);
      return;
    }
    const u = new SpeechSynthesisUtterance(text);
    u.lang = pick.voice?.lang || langTag(seg.lang);
    if (pick.voice) u.voice = pick.voice;
    u.pitch = pick.pitch;
    u.rate = get().speed;
    u.onend = () => {
      if (myGen === generation) speakNext();
    };
    u.onerror = (e) => {
      if (myGen !== generation) return;
      if (e.error === 'interrupted' || e.error === 'canceled') return;
      generation++;
      set({ playing: false });
      if (e.error === 'not-allowed') {
        pushNotice('The browser blocked audio until you interact with the page. Press play to start.', 'warn', 'speak-error');
      } else {
        pushNotice(`Could not speak this line (${e.error}). Press play to try again, or skip to the next line.`, 'error', 'speak-error');
      }
    };
    liveUtterance = u;
    if (s.paused) s.resume();
    s.speak(u);
  };

  // Speaking immediately after cancel() can drop the new utterance in Chrome.
  pendingTimer = window.setTimeout(() => {
    pendingTimer = undefined;
    speakNext();
  }, delay);
}

function onSegmentDone(myGen: number): void {
  if (myGen !== generation) return;
  liveUtterance = null;
  const state = get();
  if (!state.playing) return;
  if (state.repeat) {
    speakCurrent(400);
    return;
  }
  const idx = state.queue.findIndex((s) => s.id === state.currentId);
  const next = state.queue[idx + 1];
  if (next) {
    set({ currentId: next.id });
    speakCurrent();
    return;
  }
  advancePage(1);
}

/** Move to the next/previous page while playing (end of page, or skipping an unreadable page). */
function advancePage(dir: 1 | -1): void {
  const { book, page } = get();
  if (!book) return;
  const target = page + dir;
  if (target < 0 || target >= book.pages) {
    silence();
    set({ playing: false });
    pushNotice(dir > 0 ? 'End of the book.' : 'Start of the book.', 'info', 'book-edge');
    return;
  }
  void loadPage(target, { at: dir > 0 ? 'start' : 'end', direction: dir });
}

/** Called when playback reaches a page with nothing to read. */
function skipEmptyPage(dir: 1 | -1): void {
  const { script, page } = get();
  const label = `Page ${page + 1}`;
  pushNotice(
    script?.needs_ocr
      ? `${label} is a scanned image with no readable text yet. Skipping it.`
      : `${label} has nothing to read in this mode. Skipping it.`,
    'info',
    'skip-page',
  );
  silence();
  const myGen = generation;
  const myLoad = pageLoadId;
  pendingTimer = window.setTimeout(() => {
    pendingTimer = undefined;
    if (myGen !== generation || myLoad !== pageLoadId || !get().playing) return;
    advancePage(dir);
  }, SKIP_DELAY_MS);
}

type LoadOptions = {
  /** Segment to select (e.g. the saved position). */
  segmentId?: string | null;
  /** Without segmentId: select the first or last segment. */
  at?: 'start' | 'end';
  /** Direction to keep going if this page turns out to be empty while playing. */
  direction?: 1 | -1;
};

async function loadPage(page: number, opts: LoadOptions = {}): Promise<void> {
  const { book } = get();
  if (!book) return;
  const target = Math.min(Math.max(0, Math.floor(page)), Math.max(0, book.pages - 1));
  const myLoad = ++pageLoadId;
  silence();
  // Keep the old script while the same page reloads; otherwise clear it so stale highlights vanish.
  const samePage = get().page === target && get().script?.page === target;
  set({
    page: target,
    scriptStatus: 'loading',
    scriptError: null,
    ...(samePage ? {} : { script: null, queue: [], currentId: opts.segmentId ?? null }),
  });

  let script: PageScript;
  try {
    script = await fetchScript(book, target);
  } catch (err) {
    if (myLoad !== pageLoadId) return;
    set({ scriptStatus: 'error', scriptError: errorMessage(err), playing: false });
    return;
  }
  if (myLoad !== pageLoadId || get().book?.id !== book.id) return;

  const queue = buildQueue(script.segments, queueOptions());
  let currentId: string | null = null;
  if (opts.segmentId) {
    currentId = queue[startIndexFor(script.segments, queue, opts.segmentId)]?.id ?? null;
  }
  if (!currentId) currentId = (opts.at === 'end' ? queue[queue.length - 1] : queue[0])?.id ?? null;

  set({ script, queue, currentId, scriptStatus: 'ready', scriptError: null });
  persistPosition();
  prefetch(target + 1);

  if (!get().playing) return;
  if (queue.length === 0) skipEmptyPage(opts.direction ?? 1);
  else speakCurrent();
}

// ---------------------------------------------------------------- public API

/** Open a book and restore its saved position. Does not start playing. */
export async function openBook(book: Book): Promise<void> {
  silence();
  if (get().book?.id !== book.id) {
    scriptCache.clear();
    speakerVoices.clear();
  }
  const saved = loadPosition(book.id);
  const page = saved ? Math.min(saved.page, Math.max(0, book.pages - 1)) : 0;
  set({ book, page, script: null, queue: [], currentId: saved?.segmentId ?? null, playing: false, scriptStatus: 'idle' });
  await loadPage(page, { segmentId: saved?.segmentId ?? null });
}

export function closeBook(): void {
  silence();
  pageLoadId++;
  scriptCache.clear();
  speakerVoices.clear();
  set({ book: null, script: null, queue: [], currentId: null, playing: false, scriptStatus: 'idle', scriptError: null });
}

export async function play(): Promise<void> {
  const state = get();
  if (!state.book) return;
  if (!synth) {
    pushNotice('Speech is not available in this browser. Try Microsoft Edge or Google Chrome.', 'error', 'no-tts');
    return;
  }
  set({ playing: true });
  if (state.scriptStatus === 'error' || state.scriptStatus === 'idle') {
    await loadPage(state.page, { segmentId: state.currentId });
    return;
  }
  if (state.scriptStatus === 'loading') return; // loadPage starts speaking when ready
  await initVoices();
  if (!get().playing) return;
  const { queue, currentId } = get();
  if (queue.length === 0) {
    skipEmptyPage(1);
    return;
  }
  if (!queue.some((s) => s.id === currentId)) set({ currentId: queue[0]?.id ?? null });
  speakCurrent(30);
}

export function pause(): void {
  silence();
  set({ playing: false });
  persistPosition();
}

export function togglePlay(): void {
  if (get().playing) pause();
  else void play();
}

/** Start reading from a segment (clicked in the page or the script panel). */
export function playFrom(segmentId: string): void {
  const { script, queue } = get();
  if (!script) return;
  const idx = startIndexFor(script.segments, queue, segmentId);
  const seg = queue[idx];
  if (!seg) {
    pushNotice('Nothing to read from here in the current reading mode.', 'info', 'nothing-here');
    return;
  }
  if (!synth) {
    set({ currentId: seg.id });
    persistPosition();
    pushNotice('Speech is not available in this browser. Try Microsoft Edge or Google Chrome.', 'error', 'no-tts');
    return;
  }
  set({ currentId: seg.id, playing: true });
  void initVoices().then(() => {
    if (get().playing && get().currentId === seg.id) speakCurrent(30);
  });
}

export function nextSegment(): void {
  const { queue, currentId, playing, scriptStatus } = get();
  if (scriptStatus !== 'ready') return;
  const idx = queue.findIndex((s) => s.id === currentId);
  const next = queue[idx + 1];
  if (next) {
    set({ currentId: next.id });
    if (playing) speakCurrent(30);
    else persistPosition();
    return;
  }
  nextPage();
}

export function prevSegment(): void {
  const { queue, currentId, playing, scriptStatus, page } = get();
  if (scriptStatus !== 'ready') return;
  const idx = queue.findIndex((s) => s.id === currentId);
  const prev = idx > 0 ? queue[idx - 1] : undefined;
  if (prev) {
    set({ currentId: prev.id });
    if (playing) speakCurrent(30);
    else persistPosition();
    return;
  }
  if (page > 0) void loadPage(page - 1, { at: 'end', direction: -1 });
}

/** Jump to a page (0-based). Keeps playing if it was playing. */
export function goToPage(page: number): void {
  const { book } = get();
  if (!book) return;
  void loadPage(page, { at: 'start', direction: 1 });
}

export function nextPage(): void {
  const { book, page } = get();
  if (!book || page + 1 >= book.pages) {
    pushNotice('This is the last page.', 'info', 'book-edge');
    return;
  }
  goToPage(page + 1);
}

export function prevPage(): void {
  const { page } = get();
  if (page <= 0) {
    pushNotice('This is the first page.', 'info', 'book-edge');
    return;
  }
  goToPage(page - 1);
}

/** Retry loading the current page after an error. */
export function reloadPage(): void {
  const { page, currentId } = get();
  void loadPage(page, { segmentId: currentId });
}

export function setSpeed(speed: number): void {
  set({ speed });
  if (get().playing) speakCurrent(30); // restart the line so the new rate applies now
}

export function stepSpeed(dir: 1 | -1): void {
  const { speed } = get();
  const idx = SPEEDS.findIndex((s) => s === speed);
  const next = SPEEDS[Math.min(SPEEDS.length - 1, Math.max(0, (idx < 0 ? 2 : idx) + dir))];
  if (next !== undefined && next !== speed) {
    setSpeed(next);
    pushNotice(`Speed ${next}x`, 'info', 'speed');
  }
}

export function setRepeat(repeat: boolean): void {
  set({ repeat });
}

/** Rebuild the queue after the reading mode or phonetics setting changed. */
function refilter(): void {
  const { script, currentId, playing } = get();
  if (!script) return;
  const queue = buildQueue(script.segments, queueOptions());
  let nextId: string | null = null;
  if (currentId) nextId = queue[startIndexFor(script.segments, queue, currentId)]?.id ?? null;
  if (!nextId) nextId = queue[0]?.id ?? null;
  const changed = nextId !== currentId;
  set({ queue, currentId: nextId });
  persistPosition();
  if (!playing) return;
  if (queue.length === 0) skipEmptyPage(1);
  else if (changed) speakCurrent(30);
}

export function setMode(mode: 'all' | 'target' | 'base'): void {
  set({ mode });
  refilter();
}

export function setReadPhonetics(readPhonetics: boolean): void {
  set({ readPhonetics });
  refilter();
}

export function setVoiceSettings(voiceSettings: VoiceSettings): void {
  set({ voiceSettings });
  speakerVoices.clear();
}

const SAMPLES: Record<string, string> = {
  en: 'Hello! This is how I will read the English parts of your book.',
  fr: "Bonjour ! Je m'appelle Claire. Comment allez-vous aujourd'hui ?",
  es: '¡Hola! Así sonará el español de tu libro.',
  de: 'Hallo! So klingt das Deutsch in deinem Buch.',
  it: 'Ciao! Ecco come suonerà l’italiano del tuo libro.',
};

/** Play a short sample with the given voice (or the automatic choice when voiceURI is null). */
export function previewVoice(lang: string, voiceURI: string | null): void {
  pause();
  if (!synth) {
    pushNotice('Speech is not available in this browser.', 'error', 'no-tts');
    return;
  }
  const code = primaryLang(lang);
  const voice = findVoice(get().voices, voiceURI) ?? defaultVoiceFor(code);
  const u = new SpeechSynthesisUtterance(SAMPLES[code] ?? SAMPLES.en);
  u.lang = voice?.lang || langTag(code);
  if (voice) u.voice = voice;
  u.rate = get().speed;
  liveUtterance = u;
  synth.speak(u);
}

/** For debugging in devtools: whether an utterance is in flight. */
export function isSpeaking(): boolean {
  return liveUtterance !== null && (synth?.speaking ?? false);
}
