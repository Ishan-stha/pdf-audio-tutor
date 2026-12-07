/**
 * Speech backends: the two ways the engine can say one segment.
 *
 * - WebSpeechBackend: the browser's speechSynthesis, chunk by chunk (Chrome cuts
 *   off utterances after ~15 s, so text is split into <= 180 character chunks).
 * - NeuralSpeech: Piper audio from our server played in an <audio> element, with
 *   speed as playbackRate (pitch preserved) and the next lines preloaded.
 *
 * Both follow the same contract: speak() replaces whatever was playing, stop()
 * is immediate, and after stop() (or a newer speak()) no callback of the old
 * utterance fires. The engine adds its own generation check on top.
 */
import { errorMessage, fetchTtsAudio } from '../api';
import { audioKey, LruMap, neuralParts } from './neural';
import { chunkText } from './queue';

export type SpeakError = {
  /** blocked: autoplay policy; server: Piper/network failed; browser: the speech engine failed */
  kind: 'blocked' | 'server' | 'browser';
  message: string;
};

export type SpeakCallbacks = {
  onEnd: () => void;
  onError: (e: SpeakError) => void;
};

export interface SpeechBackend<Options> {
  speak(opts: Options & SpeakCallbacks): void;
  stop(): void;
  /** Change the speed of the line being read without restarting it. false = not supported. */
  setRate(rate: number): boolean;
  readonly speaking: boolean;
}

// ---------------------------------------------------------------- Web Speech API

export type WebSpeechOptions = {
  text: string;
  /** BCP-47 tag for the utterance */
  lang: string;
  voice: SpeechSynthesisVoice | null;
  pitch: number;
  rate: number;
};

export class WebSpeechBackend implements SpeechBackend<WebSpeechOptions> {
  private readonly synth: SpeechSynthesis | null;
  private token = 0;
  /** Keeps the live utterance referenced: Chrome may skip `onend` for garbage-collected ones. */
  private live: SpeechSynthesisUtterance | null = null;

  constructor(synth: SpeechSynthesis | null) {
    this.synth = synth;
  }

  get available(): boolean {
    return this.synth !== null;
  }

  get speaking(): boolean {
    return this.live !== null && (this.synth?.speaking ?? false);
  }

  speak(opts: WebSpeechOptions & SpeakCallbacks): void {
    this.stop();
    const s = this.synth;
    if (!s) {
      opts.onError({ kind: 'browser', message: 'Speech is not available in this browser.' });
      return;
    }
    const my = this.token;
    const chunks = chunkText(opts.text);
    let index = 0;
    const next = () => {
      if (my !== this.token) return;
      const text = chunks[index++];
      if (text === undefined) {
        this.live = null;
        opts.onEnd();
        return;
      }
      const u = new SpeechSynthesisUtterance(text);
      u.lang = opts.lang;
      if (opts.voice) u.voice = opts.voice;
      u.pitch = opts.pitch;
      u.rate = opts.rate;
      u.onend = () => {
        if (my === this.token) next();
      };
      u.onerror = (e) => {
        if (my !== this.token) return;
        if (e.error === 'interrupted' || e.error === 'canceled') return;
        this.token++;
        this.live = null;
        opts.onError(
          e.error === 'not-allowed'
            ? { kind: 'blocked', message: e.error }
            : { kind: 'browser', message: e.error },
        );
      };
      this.live = u;
      if (s.paused) s.resume();
      s.speak(u);
    };
    next();
  }

  stop(): void {
    this.token++;
    this.live = null;
    this.synth?.cancel();
  }

  setRate(): boolean {
    return false; // an utterance's rate is fixed once it starts
  }
}

// ---------------------------------------------------------------- Piper audio

export type NeuralOptions = {
  text: string;
  voiceId: string;
  rate: number;
};

/**
 * One fetched line: its audio as an object URL, in its own <audio> element that
 * has already loaded it, so play() starts at once (re-pointing one shared element
 * at a new source cost 200-600 ms per line in Chrome).
 */
type Loaded = { url: string; el: HTMLAudioElement };

/**
 * iPhones and iPads let an <audio> element start by itself only after it has been played
 * during a tap. Every line has its own element, so there the first tap starts a set of
 * silent ones, and lines reuse them.
 */
const IOS = /iP(hone|ad|od)/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
const IOS_ELEMENTS = 14;
const SILENCE = 'data:audio/wav;base64,UklGRiYAAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAAZGF0YQIAAAAAAA==';
const spare: HTMLAudioElement[] = [];

export function unlockAudioOnFirstTap(): void {
  if (!IOS) return;
  document.addEventListener(
    'click',
    () => {
      for (let i = 0; i < IOS_ELEMENTS; i++) {
        const el = new Audio(SILENCE);
        el.play().catch(() => undefined);
        spare.push(el);
      }
    },
    { capture: true, once: true },
  );
}

/** How many lines of audio to keep in memory (about 100-400 kB each). */
const MAX_LOADED = IOS ? 8 : 40;

export class NeuralSpeech implements SpeechBackend<NeuralOptions> {
  private token = 0;
  /** The line being played (or paused). */
  private current: Loaded | null = null;
  /** Evicted while playing: released once playback moves on. */
  private orphaned = new Set<Loaded>();
  private readonly loaded = new LruMap<Promise<Loaded>>(MAX_LOADED, (p) => {
    p.then((l) => this.release(l), () => undefined);
  });
  private preloadQueue: { voiceId: string; text: string }[] = [];
  private preloading = false;
  maxText = 2000;

  get speaking(): boolean {
    return this.current !== null && !this.current.el.paused;
  }

  private release(l: Loaded): void {
    if (l === this.current) this.orphaned.add(l);
    else NeuralSpeech.dispose(l);
  }

  private static dispose(l: Loaded): void {
    l.el.removeAttribute('src');
    l.el.load();
    URL.revokeObjectURL(l.url);
    if (IOS) spare.push(l.el);
  }

  private setCurrent(l: Loaded | null): void {
    const prev = this.current;
    this.current = l;
    if (prev && prev !== l && this.orphaned.delete(prev)) NeuralSpeech.dispose(prev);
  }

  /** Audio for one piece of text, fetched and decoded once and kept for a while. */
  load(voiceId: string, text: string): Promise<Loaded> {
    const key = audioKey(voiceId, text);
    const hit = this.loaded.get(key);
    if (hit) return hit;
    const p = fetchTtsAudio(voiceId, text).then((blob) => {
      const url = URL.createObjectURL(blob);
      const el = spare.pop() ?? new Audio();
      el.preload = 'auto';
      el.src = url;
      el.load();
      return { url, el };
    });
    this.loaded.set(key, p);
    p.catch(() => {
      // Failed loads are not kept, so a retry can succeed.
      if (this.loaded.get(key) === p) this.loaded.delete(key);
    });
    return p;
  }

  /** Start fetching the first piece of a line that is about to be spoken. */
  warm(voiceId: string, text: string): void {
    const first = neuralParts(text, this.maxText)[0];
    if (first) void this.load(voiceId, first).catch(() => undefined);
  }

  /**
   * Fetch these lines one after another in the background (replacing any earlier
   * preload list), so the server works on the line that plays next first.
   */
  preload(items: { voiceId: string; text: string }[]): void {
    this.preloadQueue = items.flatMap((it) => neuralParts(it.text, this.maxText).map((text) => ({ voiceId: it.voiceId, text })));
    if (this.preloading) return;
    this.preloading = true;
    const step = () => {
      const item = this.preloadQueue.shift();
      if (!item) {
        this.preloading = false;
        return;
      }
      this.load(item.voiceId, item.text).then(step, step);
    };
    step();
  }

  speak(opts: NeuralOptions & SpeakCallbacks): void {
    this.stop();
    const my = this.token;
    const parts = neuralParts(opts.text, this.maxText);
    let index = 0;
    const fail = (e: SpeakError) => {
      if (my !== this.token) return;
      this.token++;
      opts.onError(e);
    };
    const next = () => {
      if (my !== this.token) return;
      const text = parts[index++];
      if (text === undefined) {
        opts.onEnd();
        return;
      }
      // Ask for the following piece while this one plays (long segments only).
      const following = parts[index];
      this.load(opts.voiceId, text).then(
        (line) => {
          if (my !== this.token) return;
          if (following) void this.load(opts.voiceId, following).catch(() => undefined);
          const a = line.el;
          a.onended = () => {
            if (my === this.token) next();
          };
          a.onerror = () => fail({ kind: 'server', message: 'The audio could not be played.' });
          this.setCurrent(line);
          a.currentTime = 0; // the same line again (repeat, previous line)
          a.preservesPitch = true;
          a.playbackRate = opts.rate;
          a.play().catch((err: unknown) => {
            if (my !== this.token) return; // interrupted by stop() or a newer line
            const name = err instanceof DOMException ? err.name : '';
            if (name === 'AbortError') return;
            fail(
              name === 'NotAllowedError'
                ? { kind: 'blocked', message: 'not-allowed' }
                : { kind: 'browser', message: errorMessage(err) },
            );
          });
        },
        (err: unknown) => fail({ kind: 'server', message: errorMessage(err) }),
      );
    };
    next();
  }

  stop(): void {
    this.token++;
    const l = this.current;
    if (l) {
      l.el.onended = null;
      l.el.onerror = null;
      l.el.pause();
    }
    this.setCurrent(null);
  }

  setRate(rate: number): boolean {
    if (this.current) this.current.el.playbackRate = rate;
    return true;
  }

  /** Forget preloaded audio (e.g. when another book is opened). */
  clear(): void {
    this.preloadQueue = [];
    this.loaded.clear();
  }
}
