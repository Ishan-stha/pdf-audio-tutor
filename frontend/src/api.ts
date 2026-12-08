import { filenameFromDisposition, type InstallInfo, type NeuralLangPrefs, type TtsCatalog } from './player/neural';
import { SESSION_HEADERS, type ServerConfig } from './server';
import type { Book, Gender, PageScript, ReadingMode } from './types';

const BASE = '/api';

export class ApiError extends Error {
  readonly status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

type FastApiDetail = string | { msg?: string; loc?: unknown[] }[] | undefined;

function describeStatus(status: number): string {
  if (status === 404) return 'Not found.';
  if (status === 413) return 'That file is too large for the server.';
  if (status === 415) return 'That file type is not supported. Please choose a PDF.';
  if (status === 422) return 'The server could not process that request.';
  if (status >= 500) return 'The server ran into a problem. Please try again.';
  return `Request failed (HTTP ${status}).`;
}

/** Turn an error response body into a readable sentence. */
function messageFromBody(body: string, status: number): string {
  if (!body) return describeStatus(status);
  try {
    const parsed = JSON.parse(body) as { detail?: FastApiDetail; message?: string };
    const detail = parsed.detail;
    if (typeof detail === 'string' && detail.trim()) return detail;
    if (Array.isArray(detail) && detail.length > 0) {
      return detail.map((d) => d.msg ?? 'Invalid input').join('; ');
    }
    if (typeof parsed.message === 'string' && parsed.message.trim()) return parsed.message;
  } catch {
    // Not JSON: fall through to plain text, if it is short and not an HTML page.
    const text = body.trim();
    if (text.length > 0 && text.length < 300 && !text.startsWith('<')) return text;
  }
  return describeStatus(status);
}

const NETWORK_MESSAGE = ['localhost', '127.0.0.1'].includes(window.location.hostname)
  ? 'Cannot reach the server. Make sure the backend is running on port 8000, then try again.'
  : 'Cannot reach the server. Check your connection, or wait a minute if the demo is restarting, then try again.';

function withSession(init?: RequestInit): RequestInit {
  return { ...init, headers: { ...(init?.headers as Record<string, string> | undefined), ...SESSION_HEADERS } };
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(BASE + path, withSession(init));
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err;
    throw new ApiError(NETWORK_MESSAGE, 0);
  }
  if (!res.ok) {
    const body = await res.text().catch(() => '');
    // The Vite proxy answers 502/504 with an empty body when the backend is down.
    if ((res.status === 502 || res.status === 504) && !body) throw new ApiError(NETWORK_MESSAGE, res.status);
    throw new ApiError(messageFromBody(body, res.status), res.status);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export function getServerConfig(): Promise<ServerConfig> {
  return request<ServerConfig>('/config');
}

export function listBooks(): Promise<Book[]> {
  return request<Book[]>('/books');
}

export function getBook(id: string): Promise<Book> {
  return request<Book>(`/books/${encodeURIComponent(id)}`);
}

export function loadSampleBook(): Promise<Book> {
  return request<Book>('/books/sample', { method: 'POST' });
}

export function deleteBook(id: string): Promise<void> {
  return request<void>(`/books/${encodeURIComponent(id)}`, { method: 'DELETE' });
}

export function getPageScript(id: string, page: number, signal?: AbortSignal): Promise<PageScript> {
  return request<PageScript>(`/books/${encodeURIComponent(id)}/pages/${page}`, { signal });
}

/** The page's pronunciation guides in another script, by segment id. `page` is 0-based. */
export function getPronunciation(id: string, page: number, script: string, signal?: AbortSignal): Promise<Record<string, string>> {
  return request<Record<string, string>>(`/books/${encodeURIComponent(id)}/pages/${page}/pronunciation/${encodeURIComponent(script)}`, { signal });
}

export function bookFileUrl(id: string): string {
  return `${BASE}/books/${encodeURIComponent(id)}/file`;
}

/**
 * Upload a PDF. Uses XMLHttpRequest because fetch() cannot report upload progress.
 * `onProgress` receives a fraction 0..1 (or null when the size is unknown).
 */
export function uploadBook(file: File, onProgress?: (fraction: number | null) => void): Promise<Book> {
  return new Promise<Book>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${BASE}/books`);
    for (const [k, v] of Object.entries(SESSION_HEADERS)) xhr.setRequestHeader(k, v);
    xhr.responseType = 'text';
    xhr.upload.onprogress = (e) => {
      onProgress?.(e.lengthComputable ? e.loaded / e.total : null);
    };
    xhr.onerror = () => reject(new ApiError(NETWORK_MESSAGE, 0));
    xhr.onabort = () => reject(new ApiError('Upload cancelled.', 0));
    xhr.onload = () => {
      const body = typeof xhr.responseText === 'string' ? xhr.responseText : '';
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(body) as Book);
        } catch {
          reject(new ApiError('The server sent an unexpected response.', xhr.status));
        }
        return;
      }
      if ((xhr.status === 502 || xhr.status === 504) && !body) {
        reject(new ApiError(NETWORK_MESSAGE, xhr.status));
        return;
      }
      reject(new ApiError(messageFromBody(body, xhr.status), xhr.status));
    };
    const form = new FormData();
    form.append('file', file, file.name);
    xhr.send(form);
  });
}

/** Readable message for anything thrown by the functions above. */
export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error && err.message) return err.message;
  return 'Something went wrong.';
}

// ---------------------------------------------------------------- neural voices (Piper) and MP3 export

export function getTtsCatalog(): Promise<TtsCatalog> {
  return request<TtsCatalog>('/tts/voices');
}

export function installTtsVoice(id: string): Promise<InstallInfo> {
  return request<InstallInfo>(`/tts/voices/${encodeURIComponent(id)}/install`, { method: 'POST' });
}

/** Raw fetch that turns error responses into ApiError, like request() does. */
async function fetchOk(path: string, init: RequestInit): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(BASE + path, withSession(init));
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err;
    throw new ApiError(NETWORK_MESSAGE, 0);
  }
  if (!res.ok) {
    const body = await res.text().catch(() => '');
    if ((res.status === 502 || res.status === 504) && !body) throw new ApiError(NETWORK_MESSAGE, res.status);
    throw new ApiError(messageFromBody(body, res.status), res.status);
  }
  return res;
}

/** WAV audio of `text` read by a Piper voice. */
export async function fetchTtsAudio(voice: string, text: string, signal?: AbortSignal): Promise<Blob> {
  const res = await fetchOk('/tts', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ voice, text }),
    signal,
  });
  return res.blob();
}

export type ExportBody = {
  first_page: number;
  last_page: number;
  mode: ReadingMode;
  read_phonetics: boolean;
  voices: Record<string, NeuralLangPrefs>;
  genders: Record<string, Gender>;
};

export type PrepareResult = { page: number; lines: number; cached: number; skipped: number; seconds: number };

/** Synthesize one page of an export into the server's cache (for progress). `page` is 1-based. */
export function prepareExport(bookId: string, body: ExportBody, page: number, signal?: AbortSignal): Promise<PrepareResult> {
  return request<PrepareResult>(`/books/${encodeURIComponent(bookId)}/export/prepare`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...body, page }),
    signal,
  });
}

export type ExportResult = { blob: Blob; filename: string; seconds: number; skipped: number };

export async function exportAudio(bookId: string, body: ExportBody, signal?: AbortSignal): Promise<ExportResult> {
  const res = await fetchOk(`/books/${encodeURIComponent(bookId)}/export`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  });
  const fallback = `pages ${body.first_page}-${body.last_page}.mp3`;
  return {
    blob: await res.blob(),
    filename: filenameFromDisposition(res.headers.get('Content-Disposition'), fallback),
    seconds: Number(res.headers.get('X-Export-Seconds') ?? 0),
    skipped: Number(res.headers.get('X-Export-Skipped') ?? 0),
  };
}
