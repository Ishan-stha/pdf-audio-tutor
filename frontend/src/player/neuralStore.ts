/**
 * State for neural (Piper) voices, kept apart from the main player store:
 * the user's engine and voice choices (saved in localStorage), and the server's
 * voice catalog with install progress.
 */
import { create } from 'zustand';
import { errorMessage, getTtsCatalog, installTtsVoice } from '../api';
import { cleanNeuralSettings, type NeuralLangPrefs, type NeuralSettings, type TtsCatalog } from './neural';
import { readJson, writeJson } from './storage';

type NeuralState = {
  settings: NeuralSettings;
  catalog: TtsCatalog | null;
  catalogStatus: 'idle' | 'loading' | 'ready' | 'error';
  catalogError: string | null;
};

export const useNeural = create<NeuralState>()(() => ({
  settings: cleanNeuralSettings(readJson<unknown>('neural', {})),
  catalog: null,
  catalogStatus: 'idle',
  catalogError: null,
}));

useNeural.subscribe((s, prev) => {
  if (s.settings !== prev.settings) writeJson('neural', s.settings);
});

let pollTimer: number | undefined;

/** Load the voice list from the server; keeps polling while a voice is downloading. */
export async function refreshCatalog(): Promise<void> {
  if (pollTimer !== undefined) {
    window.clearTimeout(pollTimer);
    pollTimer = undefined;
  }
  if (!useNeural.getState().catalog) useNeural.setState({ catalogStatus: 'loading' });
  try {
    const catalog = await getTtsCatalog();
    useNeural.setState({ catalog, catalogStatus: 'ready', catalogError: null });
    if (catalog.voices.some((v) => v.install.state === 'downloading')) {
      pollTimer = window.setTimeout(() => void refreshCatalog(), 700);
    }
  } catch (err) {
    useNeural.setState({ catalogStatus: 'error', catalogError: errorMessage(err) });
  }
}

export async function installVoice(id: string): Promise<void> {
  try {
    await installTtsVoice(id);
  } catch (err) {
    useNeural.setState({ catalogError: errorMessage(err) });
  }
  await refreshCatalog();
}

export function setNeuralSettings(patch: Partial<NeuralSettings>): void {
  useNeural.setState((s) => ({ settings: { ...s.settings, ...patch } }));
}

export function setNeuralLangPrefs(lang: string, prefs: NeuralLangPrefs): void {
  useNeural.setState((s) => ({ settings: { ...s.settings, voices: { ...s.settings.voices, [lang]: prefs } } }));
}

/** Use neural voices unless the user has already chosen. */
export function preferNeuralVoices(): void {
  if (readJson<{ engine?: unknown } | null>('neural', null)?.engine === undefined) setNeuralSettings({ engine: 'neural' });
}

/** Neural voices are chosen and the server can speak with them. */
export function neuralEnabled(): boolean {
  const { settings, catalog } = useNeural.getState();
  return settings.engine === 'neural' && !!catalog?.engine.available;
}
