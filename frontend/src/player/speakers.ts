/**
 * The user's corrections to detected dialogue speakers (Linear PER-34).
 *
 * The parser guesses each speaker's gender from names, titles, context and French
 * agreement, and sometimes has no clue ("Alex:") or guesses wrong. The user can set
 * Female / Male per character; that choice wins over the guess, is saved per book in
 * localStorage and applies on every page where the name appears.
 */
import { create } from 'zustand';
import type { Gender } from '../types';
import { cleanOverrides, genderWithOverrides, speakerKey, type SpeakerOverrides } from './speakerRules';
import { readJson, writeJson } from './storage';

export { cleanOverrides, speakerKey, type SpeakerOverrides } from './speakerRules';

type State = {
  bookId: string | null;
  /** lower-cased speaker name -> gender chosen by the user */
  overrides: SpeakerOverrides;
};

export const useSpeakers = create<State>(() => ({ bookId: null, overrides: {} }));

const storageKey = (bookId: string) => `speakers:${bookId}`;

export function loadSpeakerOverrides(bookId: string): void {
  useSpeakers.setState({ bookId, overrides: cleanOverrides(readJson<unknown>(storageKey(bookId), {})) });
}

/** Set (or with null, clear) the user's choice for one speaker of the open book. */
export function setSpeakerGender(name: string, gender: Gender | null): void {
  const { bookId, overrides } = useSpeakers.getState();
  const next = { ...overrides };
  if (gender) next[speakerKey(name)] = gender;
  else delete next[speakerKey(name)];
  useSpeakers.setState({ overrides: next });
  if (bookId) writeJson(storageKey(bookId), next);
}

/** The gender to voice a speaker with: the user's choice if any, else the parser's guess. */
export function effectiveGender(
  name: string | null | undefined,
  detected: Gender | null | undefined,
  overrides: SpeakerOverrides = useSpeakers.getState().overrides,
): Gender | null {
  return genderWithOverrides(name, detected, overrides);
}
