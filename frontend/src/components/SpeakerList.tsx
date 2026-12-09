import { useId } from 'react';
import { effectiveGender, setSpeakerGender, speakerKey, useSpeakers } from '../player/speakers';
import type { Gender, Speaker } from '../types';

const GENDER_NAME: Record<Gender, string> = { f: 'female', m: 'male' };

function SpeakerRow({ speaker }: { speaker: Speaker }) {
  const id = useId();
  const override = useSpeakers((s) => s.overrides[speakerKey(speaker.name)] ?? null);
  const autoLabel = speaker.gender
    ? `Auto: ${GENDER_NAME[speaker.gender]} (${speaker.reason ?? 'no clue found'})`
    : 'Auto: unknown, a voice unlike the narrator';
  return (
    <li className="flex min-h-11 items-center justify-between gap-3 py-1">
      <label htmlFor={id} className="min-w-0 truncate text-sm font-semibold text-metro dark:text-metro-light">
        {speaker.name}
      </label>
      <select
        id={id}
        value={override ?? ''}
        onChange={(e) => setSpeakerGender(speaker.name, (e.target.value || null) as Gender | null)}
        className="max-w-[14rem] min-w-0 rounded-lg border border-line bg-white px-2 py-1.5 text-sm dark:border-night-3 dark:bg-night"
      >
        <option value="">{autoLabel}</option>
        <option value="f">Female voice</option>
        <option value="m">Male voice</option>
      </select>
    </li>
  );
}

/**
 * The dialogue characters found on this page, with the voice gender each one gets.
 * A choice made here is remembered for the whole book.
 */
export function SpeakerList({ speakers }: { speakers: Speaker[] }) {
  const overrides = useSpeakers((s) => s.overrides);
  if (speakers.length === 0) return null;
  const summary = speakers
    .map((s) => {
      const g = effectiveGender(s.name, s.gender, overrides);
      return g ? `${s.name} (${g.toUpperCase()})` : s.name;
    })
    .join(', ');
  return (
    <details className="group border-b border-line px-4 py-2 dark:border-night-3">
      <summary className="flex min-h-9 cursor-pointer list-none items-center gap-2 text-sm text-stone-600 dark:text-stone-300">
        <span aria-hidden="true" className="transition-transform group-open:rotate-90">
          ▸
        </span>
        <span className="font-semibold">Speakers</span>
        <span className="min-w-0 truncate text-stone-500 dark:text-stone-400">{summary}</span>
      </summary>
      <p className="mt-1 text-xs text-stone-500 dark:text-stone-400">
        Wrong voice for a character? Pick one here; it applies to the whole book.
      </p>
      <ul className="mt-1">
        {speakers.map((s) => (
          <SpeakerRow key={s.name} speaker={s} />
        ))}
      </ul>
    </details>
  );
}
