/**
 * Playback engine: reads the current page's segments aloud, one segment at a
 * time, and moves through pages on its own. Each segment is spoken by one of two
 * speech backends (speech.ts): the browser's Web Speech API, or neural Piper
 * audio from our server when the user chose neural voices.
 *
 * Rules that keep it robust:
 * - Every start/stop bumps `generation`. Callbacks from utterances started
 *   under an older generation are ignored, so the `onend` fired by
 *   speechSynthesis.cancel() can never advance the queue.
 * - Pause is stop() + remember the segment; resume restarts that segment
 *   (speechSynthesis.pause() is unreliable across browsers).
 * - Long segments are split into <= 180 character chunks for Web Speech
 *   (Chrome cuts off utterances after ~15 seconds).
 * - Neural voices: the next lines' audio is preloaded while one plays, so there
 *   is no gap; if the server fails, the line is read with a browser voice and
 *   playback stays on browser voices until the user presses play again.
 */
import { errorMessage, getPageScript } from '../api';
import type { Book, Gender, PageScript, Segment } from '../types';
import { pickNeuralVoice, upcoming, type TtsVoice } from './neural';
import { refreshCatalog, useNeural } from './neuralStore';
import { buildQueue, primaryLang, startIndexFor, type QueueOptions } from './queue';
import { NeuralSpeech, WebSpeechBackend, type SpeakError } from './speech';
import { isShadowLine, shadowStep, type ShadowTimes } from './shadow';
import { effectiveGender, useSpeakers } from './speakers';
import { loadPosition, savePosition } from './storage';
import { pushNotice, SPEEDS, usePageScripts, usePlayer, type VoiceSettings } from './store';
import {
  bestVoice,
  characterGenderBesides,
  findVoice,
  langTag,
  languageName,
  SpeakerVoiceMap,
  voicesFor,
  type VoicePick,
} from './voices';

const get = usePlayer.getState;
const set = usePlayer.setState;

const synth: SpeechSynthesis | null =
  typeof window !== 'undefined' && 'speechSynthesis' in window ? window.speechSynthesis : null;

const webSpeech = new WebSpeechBackend(synth);
const neural = new NeuralSpeech();

/** Bumped whenever speech starts or stops; stale callbacks compare against it. */
let generation = 0;
/** Bumped for every page load; stale page loads are dropped. */
let pageLoadId = 0;
let pendingTimer: number | undefined;
/** Which backend reads the current segment (for live speed changes). */
let activeBackend: 'browser' | 'neural' | null = null;
/** Set when the Piper server failed: use browser voices until the user presses play again. */
let neuralFallback = false;

/** Page scripts of the open book, by 0-based page index. */
const scriptCache = new Map<number, Promise<PageScript>>();
const speakerVoices = new SpeakerVoiceMap<SpeechSynthesisVoice>();
const warnedLangs = new Set<string>();

/** Shadowing: which segment is being repeated, how often it has played, when its current play started. */
let shadowSegId: string | null = null;
let shadowPlays = 0;
let spokenSince = 0;

/** Pause between segments, so lines do not run into each other. */
const SEGMENT_GAP_MS = 120;
/** How long the "skipping this page" notice is visible before moving on. */
const SKIP_DELAY_MS = 1200;

// ---------------------------------------------------------------- voices

let voicesReady: Promise<void> | null = null;

/** Load the voice list (it arrives asynchronously in most browsers). Call once at startup. */
export function initVoices(): Promise<void> {
  if (voicesReady) return voicesReady;
  void refreshCatalog(); // neural voices: is Piper available, which voices are installed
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
  // A character of unknown gender gets a voice unlike the narrator's (the default voice).
  const gender = genderFor(seg) ?? (def ? characterGenderBesides(def, lang) : null);
  let override: SpeechSynthesisVoice | null = null;
  if (book && lang === primaryLang(book.target_lang)) {
    if (gender === 'm') override = findVoice(voices, voiceSettings.targetMale);
    if (gender === 'f') override = findVoice(voices, voiceSettings.targetFemale);
  }
  return speakerVoices.pick(seg.speaker, gender, lang, { voices, defaultVoice: def, override });
}

const warnedNeural = new Set<string>();

/**
 * The installed Piper voice for this segment, or null to use a browser voice:
 * neural voices are off, the server failed, no Piper voice speaks the language,
 * or the chosen voice is not installed. Same choice as the MP3 export (export.py).
 */
function neuralVoiceFor(seg: Segment, quiet = false): TtsVoice | null {
  if (neuralFallback) return null;
  const { settings, catalog } = useNeural.getState();
  if (settings.engine !== 'neural' || !catalog?.engine.available) return null;
  neural.maxText = catalog.max_text;
  // genderFor() includes the user's corrections from the Speakers panel.
  const gender = seg.speaker ? genderFor(seg) : null;
  const voice = pickNeuralVoice(seg.lang, gender, settings.voices, catalog.voices, !!seg.speaker);
  if (!voice) return null;
  if (!voice.installed) {
    if (!quiet && !warnedNeural.has(voice.id)) {
      warnedNeural.add(voice.id);
      pushNotice(
        `The neural voice ${voice.name} is not installed yet, so a browser voice reads those lines. Install it in Voice settings.`,
        'warn',
        `neural-missing-${voice.id}`,
      );
    }
    return null;
  }
  return voice;
}

/** True when the current settings can make sound at all (browser voices or Piper). */
function canSpeak(): boolean {
  const { settings, catalog } = useNeural.getState();
  return synth !== null || (settings.engine === 'neural' && !!catalog?.engine.available);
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
    p.then(
      (script) => {
        // Publish it for the page view and the script panel, unless the book was closed meanwhile.
        if (scriptCache.get(page) !== p || get().book?.id !== book.id) return;
        usePageScripts.setState((s) => ({ byPage: { ...s.byPage, [page]: script } }));
      },
      () => {
        // Failed loads are not cached, so a retry can succeed.
        if (scriptCache.get(page) === p) scriptCache.delete(page);
      },
    );
  }
  return p;
}

function clearScripts(): void {
  scriptCache.clear();
  usePageScripts.setState({ byPage: {} });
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
  if (get().shadowTurn) set({ shadowTurn: false });
  if (pendingTimer !== undefined) {
    window.clearTimeout(pendingTimer);
    pendingTimer = undefined;
  }
  activeBackend = null;
  webSpeech.stop();
  neural.stop();
}

function noSpeechNotice(): void {
  pushNotice('Speech is not available in this browser. Try Microsoft Edge or Google Chrome.', 'error', 'no-tts');
}

/** A backend failed for good on this line: stop playing and say why. */
function speakFailed(myGen: number, e: SpeakError): void {
  if (myGen !== generation) return;
  generation++;
  activeBackend = null;
  set({ playing: false });
  if (e.kind === 'blocked') {
    pushNotice('The browser blocked audio until you interact with the page. Press play to start.', 'warn', 'speak-error');
  } else {
    pushNotice(`Could not speak this line (${e.message}). Press play to try again, or skip to the next line.`, 'error', 'speak-error');
  }
}

function speakWithBrowser(seg: Segment, myGen: number): void {
  if (!webSpeech.available) {
    generation++;
    set({ playing: false });
    noSpeechNotice();
    return;
  }
  warnIfMissing(seg.lang);
  const pick = voiceFor(seg);
  activeBackend = 'browser';
  webSpeech.speak({
    text: seg.text,
    lang: pick.voice?.lang || langTag(seg.lang),
    voice: pick.voice,
    pitch: pick.pitch,
    rate: get().speed,
    onEnd: () => onSegmentDone(myGen),
    onError: (e) => speakFailed(myGen, e),
  });
}

function speakWithNeural(seg: Segment, voice: TtsVoice, myGen: number): void {
  activeBackend = 'neural';
  neural.speak({
    text: seg.text,
    voiceId: voice.id,
    rate: get().speed,
    onEnd: () => onSegmentDone(myGen),
    onError: (e) => {
      if (myGen !== generation) return;
      if (e.kind !== 'server') {
        speakFailed(myGen, e);
        return;
      }
      // The Piper server failed: read with browser voices until the user presses play again.
      neuralFallback = true;
      pushNotice(
        `Neural voices are not working right now (${e.message}). Using browser voices; press play again later to retry.`,
        'warn',
        'neural-fallback',
      );
      speakWithBrowser(seg, myGen);
    },
  });
}

/** Fetch the audio of the next few lines (crossing into the next page) while this one plays. */
function preloadAfter(seg: Segment): void {
  const PRELOAD = 3;
  const { queue, book, page } = get();
  const items = upcoming(queue, seg.id, PRELOAD);
  const want = (list: Segment[]) =>
    list.flatMap((s) => {
      const v = neuralVoiceFor(s, true);
      return v ? [{ voiceId: v.id, text: s.text }] : [];
    });
  const now = want(items);
  neural.preload(now);
  if (items.length >= PRELOAD || !book || page + 1 >= book.pages) return;
  const myLoad = pageLoadId;
  fetchScript(book, page + 1).then(
    (next) => {
      if (myLoad !== pageLoadId || get().book?.id !== book.id) return;
      const first = buildQueue(next.segments, queueOptions()).slice(0, PRELOAD - items.length);
      neural.preload([...now, ...want(first)]);
    },
    () => undefined,
  );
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
  if (seg.id !== shadowSegId) {
    shadowSegId = seg.id;
    shadowPlays = 0;
  }
  persistPosition();
  const voice = neuralVoiceFor(seg);
  if (!voice && !webSpeech.available) {
    set({ playing: false });
    noSpeechNotice();
    return;
  }
  if (voice) {
    // Start fetching now, so the request overlaps the gap between lines.
    neural.warm(voice.id, seg.text);
    preloadAfter(seg);
  }

  // Speaking immediately after cancel() can drop the new utterance in Chrome.
  pendingTimer = window.setTimeout(() => {
    pendingTimer = undefined;
    if (myGen !== generation) return;
    if (get().shadowTurn) set({ shadowTurn: false });
    spokenSince = performance.now();
    if (voice) speakWithNeural(seg, voice, myGen);
    else speakWithBrowser(seg, myGen);
  }, delay);
}

function onSegmentDone(myGen: number): void {
  if (myGen !== generation) return;
  activeBackend = null;
  const state = get();
  if (!state.playing) return;
  const seg = state.queue.find((s) => s.id === state.currentId);
  const step = seg
    ? shadowStep(state.shadow, isShadowLine(seg, state.book?.target_lang ?? 'fr'), ++shadowPlays, performance.now() - spokenSince)
    : null;
  if (state.repeat || step?.again) {
    speakCurrent(step ? step.pauseMs : 400);
    if (step) set({ shadowTurn: true });
    return;
  }
  const idx = state.queue.findIndex((s) => s.id === state.currentId);
  const next = state.queue[idx + 1];
  if (next) {
    set({ currentId: next.id });
    speakCurrent(step ? step.pauseMs : SEGMENT_GAP_MS);
    if (step) set({ shadowTurn: true });
    return;
  }
  if (step) {
    // Last line of the page: leave the learner their turn before turning the page.
    set({ shadowTurn: true });
    pendingTimer = window.setTimeout(() => {
      pendingTimer = undefined;
      if (myGen !== generation) return;
      set({ shadowTurn: false });
      advancePage(1);
    }, step.pauseMs);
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
    clearScripts();
    speakerVoices.clear();
  }
  const saved = loadPosition(book.id);
  const page = saved ? Math.min(saved.page, Math.max(0, book.pages - 1)) : 0;
  set({
    book,
    page,
    viewPage: page,
    follow: true,
    jump: null,
    script: null,
    queue: [],
    currentId: saved?.segmentId ?? null,
    playing: false,
    scriptStatus: 'idle',
  });
  await loadPage(page, { segmentId: saved?.segmentId ?? null });
}

export function closeBook(): void {
  silence();
  pageLoadId++;
  clearScripts();
  speakerVoices.clear();
  set({ book: null, script: null, queue: [], currentId: null, playing: false, scriptStatus: 'idle', scriptError: null });
}

export async function play(): Promise<void> {
  const state = get();
  if (!state.book) return;
  neuralFallback = false; // pressing play retries neural voices after a server failure
  const n = useNeural.getState();
  if (n.settings.engine === 'neural' && !n.catalog?.engine.available) await refreshCatalog();
  if (!canSpeak()) {
    noSpeechNotice();
    return;
  }
  // Pressing play brings the line being read back into view.
  set({ playing: true, follow: true });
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
  if (!canSpeak()) {
    set({ currentId: seg.id, follow: true });
    persistPosition();
    noSpeechNotice();
    return;
  }
  neuralFallback = false;
  set({ currentId: seg.id, playing: true, follow: true });
  void initVoices().then(() => {
    if (get().playing && get().currentId === seg.id) speakCurrent(30);
  });
}

/**
 * Start reading from a segment on any page (a line clicked in the page view or the script
 * panel while another page is being read). Loads that page first when needed.
 */
export function playFromPage(pageIndex: number, segmentId: string): void {
  const { book, page, script } = get();
  if (!book) return;
  if (pageIndex === page && script?.page === page) {
    playFrom(segmentId);
    return;
  }
  if (!canSpeak()) {
    set({ follow: true, viewPage: pageIndex });
    void loadPage(pageIndex, { segmentId, direction: 1 });
    noSpeechNotice();
    return;
  }
  neuralFallback = false;
  silence();
  set({ playing: true, follow: true, viewPage: pageIndex });
  void initVoices().then(() => {
    if (get().playing) void loadPage(pageIndex, { segmentId, direction: 1 });
  });
}

// ---------------------------------------------------------------- page view

/**
 * The page view settled after scrolling: `viewPage` fills most of the screen.
 * - Any scroll just records the page.
 * - The user scrolling while paused makes that page the current page, so play starts there
 *   (without moving the view back to its first line).
 * - The user scrolling while playing never interrupts reading: the view stops following
 *   the line being read when it goes off screen (`lineVisible`), and follows again when
 *   the user scrolls back to it.
 */
export function viewSettled(viewPage: number, byUser: boolean, lineVisible: boolean): void {
  const { book, page, playing, follow } = get();
  if (!book || viewPage < 0 || viewPage >= book.pages) return;
  if (viewPage !== get().viewPage) set({ viewPage });
  if (!byUser) return;
  if (playing) {
    if (follow !== lineVisible) set({ follow: lineVisible });
    return;
  }
  if (viewPage !== page) {
    set({ follow: false });
    void loadPage(viewPage, { at: 'start', direction: 1 });
  }
}

/** "Back to current line": scroll the view back to the line being read. */
export function followReading(): void {
  set({ follow: true });
}

/** A page's script, from the cache or the server (does not change what is being read). */
export function loadScript(pageIndex: number): Promise<PageScript> {
  const { book } = get();
  if (!book) return Promise.reject(new Error('No book is open.'));
  return fetchScript(book, pageIndex);
}

/** The segments of a page that the current reading mode reads, in order. */
export function queueFor(script: PageScript): Segment[] {
  return buildQueue(script.segments, queueOptions());
}

export function nextSegment(): void {
  const { queue, currentId, playing, scriptStatus } = get();
  if (scriptStatus !== 'ready') return;
  const idx = queue.findIndex((s) => s.id === currentId);
  const next = queue[idx + 1];
  if (next) {
    set({ currentId: next.id, follow: true });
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
    set({ currentId: prev.id, follow: true });
    if (playing) speakCurrent(30);
    else persistPosition();
    return;
  }
  if (page > 0) {
    set({ follow: true, viewPage: page - 1 });
    void loadPage(page - 1, { at: 'end', direction: -1 });
  }
}

/** Jump to a page (0-based) and scroll the view to it. Keeps playing if it was playing. */
export function goToPage(page: number): void {
  const { book } = get();
  if (!book) return;
  const target = Math.min(Math.max(0, Math.floor(page)), Math.max(0, book.pages - 1));
  set({ follow: true, viewPage: target, jump: { page: target, seq: (get().jump?.seq ?? 0) + 1 } });
  void loadPage(target, { at: 'start', direction: 1 });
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
  if (!get().playing) return;
  // Neural audio changes speed in place (pitch preserved); a browser utterance must restart.
  if (activeBackend === 'neural' && neural.setRate(speed)) return;
  speakCurrent(30); // restart the line so the new rate applies now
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

export function setShadow(shadow: ShadowTimes): void {
  set({ shadow });
  shadowPlays = 0;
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
  if (!webSpeech.available) {
    pushNotice('Speech is not available in this browser.', 'error', 'no-tts');
    return;
  }
  const code = primaryLang(lang);
  const voice = findVoice(get().voices, voiceURI) ?? defaultVoiceFor(code);
  webSpeech.speak({
    text: SAMPLES[code] ?? SAMPLES.en ?? '',
    lang: voice?.lang || langTag(code),
    voice,
    pitch: 1,
    rate: get().speed,
    onEnd: () => undefined,
    onError: () => undefined,
  });
}

/** Play a short sample with a neural (Piper) voice. */
export function previewNeuralVoice(voiceId: string, lang: string): void {
  pause();
  const code = primaryLang(lang);
  neural.speak({
    text: SAMPLES[code] ?? SAMPLES.en ?? '',
    voiceId,
    rate: get().speed,
    onEnd: () => undefined,
    onError: (e) => pushNotice(`Could not play the sample (${e.message}).`, 'error', 'neural-preview'),
  });
}

/** For debugging in devtools: whether a line is being spoken. */
export function isSpeaking(): boolean {
  return webSpeech.speaking || neural.speaking;
}
