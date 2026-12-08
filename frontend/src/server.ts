/**
 * What kind of server this is (your own computer, or a public demo), and this
 * browser's secret: a public demo keeps a separate library for each secret.
 */
import { create } from 'zustand';
import { readJson, writeJson } from './player/storage';

/** GET /api/config */
export type ServerConfig = {
  hosted: boolean;
  max_upload_mb: number;
  export_max_pages: number;
  max_books: number | null;
  keep_hours: number | null;
  source_url: string;
  /** Google Analytics Measurement ID; only on a public demo that has one */
  ga_id: string | null;
};

export const useServer = create<ServerConfig>()(() => ({
  hosted: false,
  max_upload_mb: 200,
  export_max_pages: 30,
  max_books: null,
  keep_hours: null,
  source_url: 'https://github.com/Ishan-stha/pdf-audio-tutor',
  ga_id: null,
}));

function newSecret(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(32));
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function loadSecret(): string {
  const saved = readJson<unknown>('session', null);
  if (typeof saved === 'string' && /^[\w-]{32,128}$/.test(saved)) return saved;
  const secret = newSecret();
  writeJson('session', secret); // if storage is blocked, the library lasts until the page is reloaded
  return secret;
}

/** Sent with every request. A header, because cookies are blocked when the demo runs in an iframe. */
export const SESSION_HEADERS: Readonly<Record<string, string>> = { 'X-Session': loadSecret() };
