import { useId } from 'react';
import { previewNeuralVoice } from '../player/engine';
import { defaultNeuralVoice, formatMB, langPrefs, neuralLanguages, type TtsVoice } from '../player/neural';
import { installVoice, refreshCatalog, setNeuralLangPrefs, useNeural } from '../player/neuralStore';
import { languageName } from '../player/voices';
import { useServer } from '../server';
import type { Gender } from '../types';
import { SpeakerIcon, Spinner } from './Icons';

/** Install button, download progress, or Preview, for one Piper voice. */
function VoiceState({ voice, lang }: { voice: TtsVoice; lang: string }) {
  const { state, received, total, error } = voice.install;
  if (voice.installed) {
    return (
      <button
        type="button"
        className="btn btn-secondary shrink-0 px-3"
        onClick={() => previewNeuralVoice(voice.id, lang)}
        aria-label={`Preview ${voice.name}`}
      >
        <SpeakerIcon size={18} />
        <span className="hidden sm:inline">Preview</span>
      </button>
    );
  }
  if (state === 'downloading') {
    const pct = total > 0 ? Math.round((received / total) * 100) : 0;
    return (
      <div className="flex w-28 shrink-0 flex-col gap-1 text-xs" role="status">
        <span>Downloading {pct}%</span>
        <progress className="h-2 w-full accent-metro" max={100} value={pct} aria-label={`Downloading ${voice.name}`} />
      </div>
    );
  }
  return (
    <div className="flex shrink-0 flex-col items-end gap-1">
      <button type="button" className="btn btn-primary px-3" onClick={() => void installVoice(voice.id)}>
        Install ({formatMB(voice.size_bytes)})
      </button>
      {state === 'error' && error && <span className="max-w-56 text-xs text-red-700 dark:text-red-300">{error}</span>}
    </div>
  );
}

function GenderRow({ lang, gender, voices }: { lang: string; gender: Gender; voices: TtsVoice[] }) {
  const id = useId();
  const settings = useNeural((s) => s.settings);
  const prefs = langPrefs(settings, lang);
  const options = voices.filter((v) => v.lang === lang && v.gender === gender);
  const chosenId = gender === 'f' ? prefs.f : prefs.m;
  const selected = options.find((v) => v.id === chosenId) ?? defaultNeuralVoice(voices, lang, gender) ?? options[0];
  if (!selected) return null;
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-sm font-semibold">
        {gender === 'f' ? 'Female voice' : 'Male voice'}
      </label>
      <div className="flex items-center gap-2">
        <select
          id={id}
          className="field min-w-0 flex-1"
          value={selected.id}
          onChange={(e) => setNeuralLangPrefs(lang, { ...prefs, [gender]: e.target.value })}
        >
          {options.map((v) => (
            <option key={v.id} value={v.id}>
              {v.name} · {v.quality} · {v.license}
              {v.installed ? '' : ' · not installed'}
            </option>
          ))}
        </select>
        <VoiceState voice={selected} lang={lang} />
      </div>
    </div>
  );
}

/** Piper voices per language: female and male voice, and which one reads lines outside dialogues. */
export function NeuralVoiceSettings({ langs }: { langs: string[] }) {
  const catalog = useNeural((s) => s.catalog);
  const status = useNeural((s) => s.catalogStatus);
  const catalogError = useNeural((s) => s.catalogError);
  const settings = useNeural((s) => s.settings);
  const narratorId = useId();
  const hosted = useServer((s) => s.hosted);

  if (!catalog) {
    if (status === 'error') {
      return (
        <div className="flex flex-col items-start gap-2 text-sm">
          <p>Could not ask the server about neural voices: {catalogError}</p>
          <button type="button" className="btn btn-secondary" onClick={() => void refreshCatalog()}>
            Try again
          </button>
        </div>
      );
    }
    return (
      <p className="flex items-center gap-2 text-sm">
        <Spinner size={16} /> Checking neural voices…
      </p>
    );
  }
  if (!catalog.engine.available) {
    return (
      <div className="flex flex-col items-start gap-2 text-sm">
        <p className="text-amber-800 dark:text-amber-300">Neural voices are not available: {catalog.engine.reason}</p>
        <p>Until then, the player uses browser voices.</p>
        <button type="button" className="btn btn-secondary" onClick={() => void refreshCatalog()}>
          Check again
        </button>
      </div>
    );
  }

  const supported = neuralLanguages(catalog.voices);
  const shown = langs.filter((l) => supported.includes(l));
  const missing = langs.filter((l) => !supported.includes(l));

  return (
    <div className="flex flex-col gap-5">
      {catalogError && <p className="text-sm text-red-700 dark:text-red-300">{catalogError}</p>}
      {shown.map((lang) => {
        const prefs = langPrefs(settings, lang);
        return (
          <section key={lang} className="flex flex-col gap-3">
            <h4 className="font-bold">{languageName(lang)}</h4>
            <GenderRow lang={lang} gender="f" voices={catalog.voices} />
            <GenderRow lang={lang} gender="m" voices={catalog.voices} />
            <div className="flex items-center gap-2">
              <label htmlFor={`${narratorId}-${lang}`} className="text-sm">
                Lines outside dialogues:
              </label>
              <select
                id={`${narratorId}-${lang}`}
                className="field"
                value={prefs.narrator}
                onChange={(e) => setNeuralLangPrefs(lang, { ...prefs, narrator: e.target.value === 'm' ? 'm' : 'f' })}
              >
                <option value="f">Female voice</option>
                <option value="m">Male voice</option>
              </select>
            </div>
          </section>
        );
      })}
      {missing.length > 0 && (
        <p className="text-xs text-stone-600 dark:text-stone-300">
          No neural voice for {missing.map((l) => languageName(l)).join(', ')} yet: those lines use a browser voice.
        </p>
      )}
      <p className="text-xs text-stone-500 dark:text-stone-400">
        {hosted
          ? 'Piper voices run on the demo server.'
          : 'Piper voices run on this computer, with no internet after the one-time download from Hugging Face. Each voice is about 60–75 MB.'}{' '}
        Dialogue characters get the female or male voice; the voices and their licences are listed in
        docs/voices.md.
      </p>
    </div>
  );
}
