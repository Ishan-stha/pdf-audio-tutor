/**
 * Voice selection for the Web Speech API: language tags, ranking voices,
 * guessing a voice's gender from its name, and giving each dialogue
 * character a stable, distinct voice. Kept free of DOM globals so it can be
 * checked in Node with fake voice objects.
 */
import type { Gender } from '../types';
import { primaryLang } from './queue.ts';

/** The subset of SpeechSynthesisVoice we rely on. */
export type VoiceLike = {
  name: string;
  lang: string;
  voiceURI: string;
  localService: boolean;
  default: boolean;
};

const LANG_TAGS: Record<string, string> = {
  en: 'en-US',
  fr: 'fr-FR',
  es: 'es-ES',
  de: 'de-DE',
  it: 'it-IT',
};

/** ISO 639-1 code -> BCP-47 tag used for utterances. */
export function langTag(code: string): string {
  const lang = primaryLang(code);
  return LANG_TAGS[lang] ?? (code.trim() || 'en-US');
}

let displayNames: Intl.DisplayNames | null = null;
/** 'fr' -> 'French' */
export function languageName(code: string): string {
  const lang = primaryLang(code);
  try {
    displayNames ??= new Intl.DisplayNames(['en'], { type: 'language' });
    return displayNames.of(lang) ?? lang.toUpperCase();
  } catch {
    return lang.toUpperCase();
  }
}

export function voiceMatchesLang(voice: VoiceLike, code: string): boolean {
  return primaryLang(voice.lang) === primaryLang(code);
}

/** Higher is better. Natural/online/neural voices sound far better than legacy desktop ones. */
export function scoreVoice(voice: VoiceLike, code: string): number {
  let score = 0;
  const name = voice.name;
  if (/natural|neural/i.test(name)) score += 40;
  if (/online/i.test(name)) score += 25;
  if (/google/i.test(name)) score += 20;
  if (/premium|enhanced/i.test(name)) score += 15;
  if (voice.lang.replace('_', '-').toLowerCase() === langTag(code).toLowerCase()) score += 12;
  if (voice.default) score += 3;
  return score;
}

/** Voices for a language, best first. */
export function voicesFor<V extends VoiceLike>(voices: readonly V[], code: string): V[] {
  return voices
    .filter((v) => voiceMatchesLang(v, code))
    .map((v, i) => ({ v, i, s: scoreVoice(v, code) }))
    .sort((a, b) => b.s - a.s || a.i - b.i)
    .map((x) => x.v);
}

/** User's chosen voice if still installed, else the best available one. */
export function bestVoice<V extends VoiceLike>(voices: readonly V[], code: string, preferredURI?: string | null): V | null {
  const candidates = voicesFor(voices, code);
  if (preferredURI) {
    const chosen = candidates.find((v) => v.voiceURI === preferredURI);
    if (chosen) return chosen;
  }
  return candidates[0] ?? null;
}

export function findVoice<V extends VoiceLike>(voices: readonly V[], uri: string | null | undefined): V | null {
  if (!uri) return null;
  return voices.find((v) => v.voiceURI === uri) ?? null;
}

function normalize(s: string): string {
  return s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
}

const FEMALE: Record<string, string[]> = {
  fr: ['Denise', 'Julie', 'Hortense', 'Amélie', 'Eloise', 'Vivienne', 'Brigitte', 'Celeste', 'Coralie', 'Jacqueline', 'Yvette', 'Josephine', 'Google français'],
  en: ['Aria', 'Jenny', 'Zira', 'Sonia', 'Libby', 'Michelle', 'Emma', 'Ava', 'Samantha', 'Susan', 'Hazel', 'Google US English', 'Google UK English Female'],
};
const MALE: Record<string, string[]> = {
  fr: ['Henri', 'Paul', 'Claude', 'Remy', 'Rémy', 'Jérôme', 'Alain', 'Maurice', 'Yves', 'Thomas', 'Daniel', 'Antoine', 'Fabrice', 'Gerard', 'Lucien', 'Nicolas'],
  en: ['Guy', 'David', 'Mark', 'Ryan', 'Thomas', 'Andrew', 'Brian', 'Christopher', 'Eric', 'Roger', 'Steffan', 'George', 'Daniel', 'Google UK English Male'],
};

function nameMatches(voiceName: string, names: readonly string[]): boolean {
  const n = normalize(voiceName);
  return names.some((raw) => {
    const name = normalize(raw);
    if (name.includes(' ')) return n.includes(name);
    return new RegExp(`(^|[^a-z])${name}([^a-z]|$)`).test(n);
  });
}

/** Guess the gender of a voice from its name. null when unknown. */
export function voiceGender(voice: VoiceLike, code: string): Gender | null {
  const lang = primaryLang(code);
  if (nameMatches(voice.name, FEMALE[lang] ?? [])) return 'f';
  if (nameMatches(voice.name, MALE[lang] ?? [])) return 'm';
  const n = normalize(voice.name);
  if (/\bfemale\b|\bwoman\b/.test(n)) return 'f';
  if (/\bmale\b|\bman\b/.test(n)) return 'm';
  return null;
}

/** For a character of unknown gender: the other gender than the narrator's voice, null when that is unknown too. */
export function characterGenderBesides(narrator: VoiceLike, code: string): Gender | null {
  const g = voiceGender(narrator, code);
  return g === 'f' ? 'm' : g === 'm' ? 'f' : null;
}

export type VoicePick<V extends VoiceLike> = { voice: V | null; pitch: number };

const PITCH_VARIANTS = [1, 0.85, 1.15, 0.93, 1.07];
const FALLBACK_PITCH: Record<Gender, number[]> = {
  m: [0.8, 0.68, 0.9],
  f: [1.2, 1.35, 1.1],
};

/**
 * Remembers which voice and pitch each dialogue character uses, so the same
 * character always sounds the same for the whole book session, and two
 * characters never share both voice and pitch when it can be avoided.
 */
export class SpeakerVoiceMap<V extends VoiceLike> {
  private readonly picks = new Map<string, VoicePick<V> & { lang: string }>();

  clear(): void {
    this.picks.clear();
  }

  pick(
    speaker: string,
    gender: Gender | null,
    code: string,
    ctx: { voices: readonly V[]; defaultVoice: V | null; override?: V | null },
  ): VoicePick<V> {
    const lang = primaryLang(code);
    const key = `${lang}|${normalize(speaker.trim())}`;
    const existing = this.picks.get(key);
    if (existing) return { voice: existing.voice, pitch: existing.pitch };

    const others = [...this.picks.values()].filter((p) => p.lang === lang);
    const usage = (v: V | null) => others.filter((p) => p.voice?.voiceURI === v?.voiceURI);
    const freePitch = (v: V | null, options: number[]) => {
      const used = new Set(usage(v).map((p) => p.pitch));
      return options.find((p) => !used.has(p)) ?? options[usage(v).length % options.length] ?? 1;
    };

    let result: VoicePick<V>;
    const gendered: V[] = [];
    if (gender) {
      if (ctx.override && voiceMatchesLang(ctx.override, lang)) gendered.push(ctx.override);
      for (const v of voicesFor(ctx.voices, lang)) {
        if (voiceGender(v, lang) === gender && !gendered.includes(v)) gendered.push(v);
      }
    }

    if (gender && gendered.length > 0) {
      // Least-used matching voice; ties go to the preferred (earlier) one.
      let chosen = gendered[0] ?? null;
      let best = Infinity;
      for (const v of gendered) {
        const n = usage(v).length;
        if (n < best) {
          best = n;
          chosen = v;
        }
      }
      result = { voice: chosen, pitch: freePitch(chosen, PITCH_VARIANTS) };
    } else {
      // No voice of the right gender: shift the pitch of the default voice.
      const options = gender ? FALLBACK_PITCH[gender] : PITCH_VARIANTS;
      result = { voice: ctx.defaultVoice, pitch: freePitch(ctx.defaultVoice, options) };
    }

    this.picks.set(key, { ...result, lang });
    return result;
  }
}
