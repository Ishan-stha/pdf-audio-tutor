/** Small, failure-tolerant localStorage helpers. */

const PREFIX = 'pdf-audio-tutor:';

export function readJson<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(PREFIX + key);
    if (raw == null) return fallback;
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

export function writeJson(key: string, value: unknown): void {
  try {
    localStorage.setItem(PREFIX + key, JSON.stringify(value));
  } catch {
    // Storage full or disabled (private mode): settings just won't persist.
  }
}

export function removeKey(key: string): void {
  try {
    localStorage.removeItem(PREFIX + key);
  } catch {
    // ignore
  }
}

export type SavedPosition = { page: number; segmentId: string | null };

export function loadPosition(bookId: string): SavedPosition | null {
  const pos = readJson<SavedPosition | null>(`position:${bookId}`, null);
  if (!pos || typeof pos.page !== 'number' || !Number.isFinite(pos.page)) return null;
  return { page: Math.max(0, Math.floor(pos.page)), segmentId: typeof pos.segmentId === 'string' ? pos.segmentId : null };
}

export function savePosition(bookId: string, pos: SavedPosition): void {
  writeJson(`position:${bookId}`, pos);
}

export function forgetPosition(bookId: string): void {
  removeKey(`position:${bookId}`);
}
