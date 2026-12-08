import { chooseAnalytics, useAnalytics } from '../analytics';
import { useServer } from '../server';

/** Public demo only: asks before Google Analytics is loaded. Both answers are equally easy. */
export function AnalyticsBanner() {
  const enabled = useServer((s) => s.ga_id !== null);
  const choice = useAnalytics((s) => s.choice);
  if (!enabled || choice !== null) return null;
  return (
    <section
      aria-labelledby="analytics-title"
      className="pointer-events-auto w-full max-w-xl rounded-xl border border-metro/20 bg-white p-4 text-sm text-ink shadow-lg dark:border-night-3 dark:bg-night-2 dark:text-stone-100"
    >
      <h2 id="analytics-title" className="text-lg font-bold">
        May we count your visit?
      </h2>
      <p className="mt-1 leading-snug">
        With your OK, this demo uses Google Analytics cookies to see how many people use it and which features. Your
        PDFs, their names and their text are never sent to Google Analytics.{' '}
        <a
          className="text-metro underline underline-offset-2 dark:text-metro-light"
          href="https://policies.google.com/technologies/partner-sites"
          target="_blank"
          rel="noreferrer"
        >
          How Google uses this data
        </a>
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        <button type="button" className="btn btn-secondary flex-1" onClick={() => chooseAnalytics('denied')}>
          No thanks
        </button>
        <button type="button" className="btn btn-secondary flex-1" onClick={() => chooseAnalytics('granted')}>
          Allow
        </button>
      </div>
    </section>
  );
}
