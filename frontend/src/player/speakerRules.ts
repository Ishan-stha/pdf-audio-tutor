/** Pure rules for the user's speaker corrections (see speakers.ts). No imports, so the logic checks can run them. */
import type { Gender } from '../types';

export type SpeakerOverrides = Record<string, Gender>;

export function speakerKey(name: string): string {
  return name.trim().replace(/:\s*$/, '').toLowerCase();
}

/** Keep only well-formed entries, so a damaged localStorage value cannot break playback. */
export function cleanOverrides(raw: unknown): SpeakerOverrides {
  const out: SpeakerOverrides = {};
  if (!raw || typeof raw !== 'object') return out;
  for (const [name, g] of Object.entries(raw as Record<string, unknown>)) {
    if ((g === 'm' || g === 'f') && name.trim()) out[speakerKey(name)] = g;
  }
  return out;
}

/** The user's choice for this speaker if there is one, else the parser's guess. */
export function genderWithOverrides(
  name: string | null | undefined,
  detected: Gender | null | undefined,
  overrides: SpeakerOverrides,
): Gender | null {
  if (name) {
    const o = overrides[speakerKey(name)];
    if (o) return o;
  }
  return detected ?? null;
}
