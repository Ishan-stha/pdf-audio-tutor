import { memo, useEffect, useRef } from 'react';
import type { Gender, PageScript, Segment } from '../types';
import { languageName } from '../player/voices';
import { usePageGuides } from '../player/pronunciation';
import { primaryLang } from '../player/queue';
import { effectiveGender, useSpeakers } from '../player/speakers';
import { usePlayer } from '../player/store';
import { SpeakerList } from './SpeakerList';
import { Spinner } from './Icons';

type Props = {
  script: PageScript | null;
  loading: boolean;
  currentId: string | null;
  playableIds: ReadonlySet<string>;
  readPhonetics: boolean;
  onSelect: (segmentId: string) => void;
};

function LangBadge({ lang }: { lang: string }) {
  const code = primaryLang(lang);
  return (
    <span
      className="inline-flex h-5 min-w-7 items-center justify-center rounded bg-metro px-1 text-[0.68rem] font-bold tracking-wide text-white dark:bg-metro-light dark:text-night"
      title={languageName(code)}
    >
      <span aria-hidden="true">{code.toUpperCase()}</span>
      <span className="sr-only">{languageName(code)}</span>
    </span>
  );
}

const Row = memo(function Row({
  seg,
  gender,
  current,
  playable,
  readPhonetics,
  guide,
  guideLang,
  onSelect,
}: {
  seg: Segment;
  /** voice gender for speaker labels, after the user's corrections */
  gender: Gender | null;
  current: boolean;
  playable: boolean;
  readPhonetics: boolean;
  /** a pronunciation guide in the reader's own script */
  guide?: string;
  guideLang?: string;
  onSelect: (id: string) => void;
}) {
  if (seg.kind === 'speaker') {
    return (
      <li data-seg-id={seg.id} className="px-2 pt-3 pb-1">
        <span className="font-display text-sm font-bold tracking-wider text-metro uppercase dark:text-metro-light">
          {seg.text.replace(/:\s*$/, '')}
        </span>
        {gender && (
          <span className="ml-2 text-xs text-stone-500 dark:text-stone-400">{gender === 'f' ? 'female voice' : 'male voice'}</span>
        )}
      </li>
    );
  }
  const skippedPhonetic = seg.kind === 'phonetic' && !readPhonetics;
  const label = skippedPhonetic ? 'skipped' : !playable ? 'not in this mode' : null;
  return (
    <li data-seg-id={seg.id}>
      <button
        type="button"
        onClick={() => onSelect(seg.id)}
        aria-current={current ? 'true' : undefined}
        aria-label={`${playable ? 'Play from' : 'Start near'}: ${guide ?? seg.text}`}
        className={`flex min-h-11 w-full items-start gap-2 rounded-lg border-l-4 px-2 py-2 text-left text-sm transition-colors ${
          current
            ? 'border-signal bg-highlight/60 text-ink dark:bg-highlight/90'
            : 'border-transparent hover:bg-metro-soft dark:hover:bg-night-3'
        } ${!playable && !current && !guide ? 'opacity-55' : ''}`}
      >
        <span className="mt-0.5 shrink-0">
          <LangBadge lang={seg.lang} />
        </span>
        <span className="min-w-0 flex-1">
          {seg.speaker && (
            <span className="mr-1 text-xs font-semibold text-metro dark:text-metro-light">{seg.speaker}:</span>
          )}
          {guide && (
            <span lang={guideLang} className="mr-2 text-base font-medium">
              {guide}
            </span>
          )}
          <span
            className={`${guide ? `text-xs ${current ? '' : 'text-stone-500 dark:text-stone-400'}` : ''} ${seg.kind === 'heading' ? 'font-display text-base font-bold' : ''} ${
              seg.style === 'bold' || seg.style === 'bolditalic' ? 'font-semibold' : ''
            } ${seg.style === 'italic' || seg.style === 'bolditalic' ? 'italic' : ''} ${skippedPhonetic && !guide ? 'line-through' : ''}`}
          >
            {seg.text}
          </span>
          {label && <span className="ml-2 text-xs whitespace-nowrap text-stone-500 dark:text-stone-400">({label})</span>}
        </span>
      </button>
    </li>
  );
});

/** The page's script: every segment in reading order, click to play from one. */
export function ScriptPanel({ script, loading, currentId, playableIds, readPhonetics, onSelect }: Props) {
  const listRef = useRef<HTMLDivElement>(null);
  const overrides = useSpeakers((s) => s.overrides);
  const book = usePlayer((s) => s.book);
  const { script: guideScript, guides, error: guideError } = usePageGuides(book, script);

  // Scroll only this panel (never the window) to keep the current line visible.
  useEffect(() => {
    const box = listRef.current;
    if (!box || !currentId) return;
    const item = box.querySelector<HTMLElement>(`[data-seg-id="${CSS.escape(currentId)}"]`);
    if (!item) return;
    const top = item.offsetTop;
    const bottom = top + item.offsetHeight;
    if (top >= box.scrollTop && bottom <= box.scrollTop + box.clientHeight) return;
    const smooth = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    box.scrollTo({ top: Math.max(0, top - box.clientHeight / 3), behavior: smooth ? 'smooth' : 'auto' });
  }, [currentId, script]);

  let body;
  if (loading && !script) {
    body = (
      <p className="flex items-center gap-2 p-4 text-sm text-stone-500 dark:text-stone-400">
        <Spinner size={16} /> Reading the page…
      </p>
    );
  } else if (!script) {
    body = <p className="p-4 text-sm text-stone-500 dark:text-stone-400">No script for this page.</p>;
  } else if (script.needs_ocr) {
    body = (
      <p className="p-4 text-sm text-stone-600 dark:text-stone-300">
        This page is a scanned image and OCR found no text on it. Playback skips it.
      </p>
    );
  } else if (script.segments.length === 0) {
    body = <p className="p-4 text-sm text-stone-600 dark:text-stone-300">This page has no text.</p>;
  } else {
    body = (
      <>
      <SpeakerList speakers={script.speakers} />
      {guideError && (
        <p role="status" className="px-4 pt-3 text-xs text-amber-800 dark:text-amber-300">
          Showing the book’s own pronunciation guides. {guideError}
        </p>
      )}
      <ol className="flex flex-col gap-0.5 p-2">
        {script.segments.map((seg) => (
          <Row
            key={seg.id}
            seg={seg}
            gender={seg.kind === 'speaker' ? effectiveGender(seg.speaker ?? seg.text, seg.gender, overrides) : null}
            current={seg.id === currentId}
            playable={playableIds.has(seg.id)}
            readPhonetics={readPhonetics}
            guide={guides[seg.id]}
            guideLang={guideScript}
            onSelect={onSelect}
          />
        ))}
      </ol>
      </>
    );
  }

  return (
    <div ref={listRef} className="relative h-full overflow-y-auto overscroll-contain">
      {body}
    </div>
  );
}
