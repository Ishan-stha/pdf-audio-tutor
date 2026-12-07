import { dismissNotice, usePlayer, type NoticeTone } from '../player/store';
import { AnalyticsBanner } from './AnalyticsBanner';
import { AlertIcon, CloseIcon } from './Icons';

const TONE: Record<NoticeTone, string> = {
  info: 'border-metro/20 bg-white text-ink dark:border-night-3 dark:bg-night-2 dark:text-stone-100',
  warn: 'border-amber-400/70 bg-amber-50 text-amber-950 dark:border-amber-500/50 dark:bg-amber-950 dark:text-amber-100',
  error: 'border-signal/50 bg-red-50 text-red-950 dark:border-signal/60 dark:bg-red-950 dark:text-red-100',
};

/** Non-blocking messages, and the demo's analytics question, stacked above the player bar. */
export function Notices() {
  const notices = usePlayer((s) => s.notices);
  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-[calc(var(--player-h,0px)+0.75rem)] z-40 flex flex-col items-center gap-2 px-3">
      <div className="flex w-full flex-col items-center gap-2" role="status" aria-live="polite">
        {notices.map((n) => (
          <div
            key={n.id}
            className={`pointer-events-auto flex w-full max-w-xl items-start gap-2 rounded-xl border px-3 py-2 text-sm shadow-lg ${TONE[n.tone]}`}
          >
            {n.tone !== 'info' && <AlertIcon size={18} className="mt-0.5 shrink-0" />}
            <p className="flex-1 py-1 leading-snug">{n.text}</p>
            <button
              type="button"
              className="-my-2 -mr-2 inline-flex size-11 shrink-0 items-center justify-center rounded-full hover:bg-black/5 dark:hover:bg-white/10"
              onClick={() => dismissNotice(n.id)}
              aria-label="Dismiss message"
            >
              <CloseIcon size={16} />
            </button>
          </div>
        ))}
      </div>
      <AnalyticsBanner />
    </div>
  );
}
