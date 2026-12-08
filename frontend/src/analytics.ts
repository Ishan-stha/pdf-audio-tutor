/**
 * Google Analytics for the public demo: how many people open it, and what they use.
 *
 * - Needs a Measurement ID from the server (PDF_AUDIO_GA_ID, public demo only). The local app never has one.
 * - Nothing is loaded from Google Analytics until the visitor allows it.
 * - Events carry no details, and the page address and title are fixed: the real address contains the book's id.
 */
import { create } from 'zustand';
import { usePlayer } from './player/store';
import { readJson, writeJson } from './player/storage';
import { useServer } from './server';

export type AnalyticsEvent = 'sample_opened' | 'pdf_uploaded' | 'playback_started' | 'mp3_exported';
type Choice = 'granted' | 'denied';

declare global {
  interface Window {
    dataLayer?: unknown[];
  }
}

const KEY = 'analytics';

function loadChoice(): Choice | null {
  const saved = readJson<unknown>(KEY, null);
  return saved === 'granted' || saved === 'denied' ? saved : null;
}

/** The visitor's answer. null: not asked yet, or asked again from the footer. */
export const useAnalytics = create<{ choice: Choice | null }>()(() => ({ choice: loadChoice() }));

/** The Measurement ID Google's script was loaded with, if it was. */
let loadedId: string | null = null;

// Google's script only understands the `arguments` object, not an array.
function gtag(..._args: unknown[]): void {
  (window.dataLayer ??= []).push(arguments);
}

function setDisabled(id: string, disabled: boolean): void {
  (window as unknown as Record<string, unknown>)[`ga-disable-${id}`] = disabled;
}

function start(id: string): void {
  setDisabled(id, false);
  if (loadedId) return;
  loadedId = id;
  gtag('consent', 'default', {
    analytics_storage: 'granted',
    ad_storage: 'denied',
    ad_user_data: 'denied',
    ad_personalization: 'denied',
  });
  gtag('js', new Date());
  gtag('config', id, {
    page_location: `${window.location.origin}/`,
    page_title: 'PDF Audio Tutor',
    allow_google_signals: false,
    allow_ad_personalization_signals: false,
    // On Hugging Face the demo runs in an iframe, where other cookies are refused.
    ...(window.location.protocol === 'https:' ? { cookie_flags: 'SameSite=None;Secure' } : {}),
  });
  const script = document.createElement('script');
  script.async = true;
  script.src = `https://www.googletagmanager.com/gtag/js?id=${encodeURIComponent(id)}`;
  document.head.append(script);
}

/** Stop sending, and delete Google Analytics' cookies. */
function stop(id: string): void {
  setDisabled(id, true);
  const host = window.location.hostname.split('.');
  // Google sets its cookies on the widest domain the browser accepts.
  const domains = ['', ...host.map((_, i) => `;domain=${host.slice(i).join('.')}`)];
  for (const cookie of document.cookie.split('; ')) {
    const name = cookie.split('=')[0];
    if (!name || !/^_ga(_|$)/.test(name)) continue;
    const flags = window.location.protocol === 'https:' ? ';SameSite=None;Secure' : '';
    for (const domain of domains) document.cookie = `${name}=;path=/;max-age=0${domain}${flags}`;
  }
}

function apply(): void {
  const id = useServer.getState().ga_id;
  if (!id) return;
  if (useAnalytics.getState().choice === 'granted') start(id);
  else stop(id);
}

export function chooseAnalytics(choice: Choice): void {
  writeJson(KEY, choice);
  useAnalytics.setState({ choice });
}

/** Show the question again. Until it is answered nothing is sent. */
export function askAnalyticsAgain(): void {
  writeJson(KEY, null);
  useAnalytics.setState({ choice: null });
}

/** Count an action, if the visitor allowed it. Returns whether it was counted. */
export function track(event: AnalyticsEvent): boolean {
  if (!loadedId || useAnalytics.getState().choice !== 'granted') return false;
  gtag('event', event);
  return true;
}

/** Follow the server's settings, the visitor's choice and the player. Call once. */
export function initAnalytics(): void {
  useServer.subscribe(apply);
  useAnalytics.subscribe(apply);
  apply();

  // Playback counts once each time a book is opened, not after every pause.
  let counted = false;
  usePlayer.subscribe((state, prev) => {
    if (state.book !== prev.book) counted = false;
    if (state.playing && !prev.playing && !counted) counted = track('playback_started');
  });
}
