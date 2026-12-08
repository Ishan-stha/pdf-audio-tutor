import { useId, useMemo } from 'react';
import { previewVoice, setVoiceSettings } from '../player/engine';
import type { SpeechEngineKind } from '../player/neural';
import { setNeuralSettings, useNeural } from '../player/neuralStore';
import { GUIDE_SCRIPTS, hasGuideScripts, setGuideScript, useGuideScript, type GuideScript } from '../player/pronunciation';
import { primaryLang } from '../player/queue';
import { usePlayer, type VoiceSettings } from '../player/store';
import { bestVoice, languageName, voiceGender, voicesFor } from '../player/voices';
import { useServer } from '../server';
import type { Gender } from '../types';
import { SpeakerIcon } from './Icons';
import { Modal } from './Modal';
import { NeuralVoiceSettings } from './NeuralVoiceSettings';

/** Browser voices (Web Speech API) or neural Piper voices from the local server. */
function EngineChoice() {
  const engine = useNeural((s) => s.settings.engine);
  const hosted = useServer((s) => s.hosted);
  const options: { value: SpeechEngineKind; label: string; hint: string }[] = [
    { value: 'browser', label: 'Browser voices', hint: 'The voices of your browser and system. Nothing to install.' },
    {
      value: 'neural',
      label: hosted ? 'Neural voices (Piper)' : 'Neural voices (Piper, offline)',
      hint: `Natural voices that run on ${hosted ? 'the demo server' : 'this computer'}. Needed for MP3 export.`,
    },
  ];
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-1 text-lg font-bold text-metro dark:text-metro-light">Voices</legend>
      {options.map((o) => (
        <label key={o.value} className="flex cursor-pointer items-start gap-2 text-sm">
          <input
            type="radio"
            name="speech-engine"
            className="mt-1 accent-metro"
            checked={engine === o.value}
            onChange={() => setNeuralSettings({ engine: o.value })}
          />
          <span>
            <span className="font-semibold">{o.label}</span>
            <span className="block text-stone-600 dark:text-stone-300">{o.hint}</span>
          </span>
        </label>
      ))}
    </fieldset>
  );
}

/** The script that pronunciation guides like (bohN-zhoohr) are shown in. */
function GuideChoice() {
  const id = useId();
  const script = useGuideScript((s) => s.script);
  return (
    <section className="mt-6 flex flex-col gap-1.5 border-t border-line pt-5 dark:border-night-3">
      <label htmlFor={id} className="text-lg font-bold text-metro dark:text-metro-light">
        Pronunciation guides
      </label>
      <select id={id} className="field" value={script} onChange={(e) => setGuideScript(e.target.value as GuideScript)} aria-describedby={`${id}-hint`}>
        {GUIDE_SCRIPTS.map((g) => (
          <option key={g.value} value={g.value}>
            {g.label}
          </option>
        ))}
      </select>
      <p id={`${id}-hint`} className="text-sm text-stone-600 dark:text-stone-300">
        How the script panel writes guides like (bohN-zhoohr). Spellings are approximate: some French sounds have no
        Nepali letter, so listen to the audio too.
      </p>
    </section>
  );
}

type Props = { open: boolean; onClose: () => void };

function VoiceRow({
  label,
  lang,
  value,
  onChange,
  automaticLabel,
  gender,
}: {
  label: string;
  lang: string;
  value: string | null;
  onChange: (uri: string | null) => void;
  automaticLabel: string;
  gender?: Gender;
}) {
  const id = useId();
  const voices = usePlayer((s) => s.voices);
  const options = useMemo(() => {
    const list = voicesFor(voices, lang);
    if (!gender) return list;
    // Matching gender first, then the rest (a voice's gender is only a guess from its name).
    return [...list.filter((v) => voiceGender(v, lang) === gender), ...list.filter((v) => voiceGender(v, lang) !== gender)];
  }, [voices, lang, gender]);

  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-sm font-semibold">
        {label}
      </label>
      <div className="flex items-center gap-2">
        <select
          id={id}
          className="field min-w-0 flex-1"
          value={value ?? ''}
          onChange={(e) => onChange(e.target.value || null)}
          disabled={options.length === 0}
        >
          <option value="">{automaticLabel}</option>
          {options.map((v) => {
            const g = voiceGender(v, lang);
            return (
              <option key={v.voiceURI} value={v.voiceURI}>
                {v.name} ({v.lang}){g ? ` · ${g === 'f' ? 'female' : 'male'}` : ''}
              </option>
            );
          })}
        </select>
        <button
          type="button"
          className="btn btn-secondary shrink-0 px-3"
          onClick={() => previewVoice(lang, value)}
          disabled={options.length === 0}
          aria-label={`Preview ${label}`}
        >
          <SpeakerIcon size={18} />
          <span className="hidden sm:inline">Preview</span>
        </button>
      </div>
    </div>
  );
}

/** Choose voices per language and for male/female dialogue in the target language. */
export function SettingsDialog({ open, onClose }: Props) {
  const book = usePlayer((s) => s.book);
  const script = usePlayer((s) => s.script);
  const voices = usePlayer((s) => s.voices);
  const settings = usePlayer((s) => s.voiceSettings);
  const ttsAvailable = usePlayer((s) => s.ttsAvailable);
  const engine = useNeural((s) => s.settings.engine);

  const langs = useMemo(() => {
    const set = new Set<string>();
    if (book) {
      set.add(primaryLang(book.target_lang));
      set.add(primaryLang(book.base_lang));
    }
    script?.segments.forEach((s) => set.add(primaryLang(s.lang)));
    return [...set].filter(Boolean);
  }, [book, script]);

  const target = book ? primaryLang(book.target_lang) : 'fr';
  const update = (patch: Partial<VoiceSettings>) => setVoiceSettings({ ...settings, ...patch });

  return (
    <Modal
      open={open}
      title="Voice settings"
      onClose={onClose}
      footer={
        <button type="button" className="btn btn-primary" onClick={onClose}>
          Done
        </button>
      }
    >
      <div className="mb-6 flex flex-col gap-6">
        <EngineChoice />
        {engine === 'neural' && <NeuralVoiceSettings langs={langs} />}
        {engine === 'neural' && (
          <h3 className="-mb-3 border-t border-line pt-5 text-lg font-bold text-metro dark:border-night-3 dark:text-metro-light">
            Browser voices (used where no neural voice is installed)
          </h3>
        )}
      </div>
      {!ttsAvailable ? (
        <p className="text-sm">Speech is not available in this browser. Try Microsoft Edge or Google Chrome.</p>
      ) : voices.length === 0 ? (
        <p className="text-sm">No voices found yet. If this persists, install voices in your system speech settings.</p>
      ) : (
        <div className="flex flex-col gap-6">
          <section className="flex flex-col gap-4">
            <h3 className="text-lg font-bold text-metro dark:text-metro-light">Default voice per language</h3>
            {langs.map((lang) => {
              const name = languageName(lang);
              const auto = bestVoice(voices, lang);
              const missing = voicesFor(voices, lang).length === 0;
              return (
                <div key={lang}>
                  <VoiceRow
                    label={`${name} voice`}
                    lang={lang}
                    value={settings.defaults[lang] ?? null}
                    onChange={(uri) => {
                      const defaults = { ...settings.defaults };
                      if (uri) defaults[lang] = uri;
                      else delete defaults[lang];
                      update({ defaults });
                    }}
                    automaticLabel={auto ? `Automatic (${auto.name})` : 'Automatic'}
                  />
                  {missing && (
                    <p className="mt-1.5 text-xs text-amber-800 dark:text-amber-300">
                      No {name} voice installed. On Windows add {name} in Settings &gt; Time &amp; language &gt; Speech, or
                      use Microsoft Edge for natural voices.
                    </p>
                  )}
                </div>
              );
            })}
          </section>

          <section className="flex flex-col gap-4">
            <div>
              <h3 className="text-lg font-bold text-metro dark:text-metro-light">{languageName(target)} dialogue voices</h3>
              <p className="mt-1 text-sm text-stone-600 dark:text-stone-300">
                Used for characters in dialogues. Automatic picks a different voice for each character when it can, and
                changes the pitch when two characters must share one.
              </p>
            </div>
            <VoiceRow
              label="Female characters"
              lang={target}
              gender="f"
              value={settings.targetFemale}
              onChange={(uri) => update({ targetFemale: uri })}
              automaticLabel="Automatic"
            />
            <VoiceRow
              label="Male characters"
              lang={target}
              gender="m"
              value={settings.targetMale}
              onChange={(uri) => update({ targetMale: uri })}
              automaticLabel="Automatic"
            />
          </section>

          <p className="text-xs text-stone-500 dark:text-stone-400">
            Tip: Microsoft Edge offers free natural-sounding online voices (for example Denise and Henri in French).
          </p>
        </div>
      )}
      {hasGuideScripts(book) && <GuideChoice />}
    </Modal>
  );
}
