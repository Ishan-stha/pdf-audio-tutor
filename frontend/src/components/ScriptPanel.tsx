import { memo, useEffect, useMemo, useRef } from 'react';
import type { Gender, PageScript, Segment } from '../types';
import { groupSegments, type CardLine, type CardRole } from '../player/groups';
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

// Size and colour of each kind of card line. The soft colours are left out on the yellow
// highlight and on dimmed lines, where they would be hard to read.
const CARD_LINE: Record<CardRole, { size: string; soft: string }> = {
  phrase: { size: 'py-1.5 text-base/6 font-semibold', soft: '' },
  mark: { size: 'py-1 text-xs/4', soft: 'text-stone-600 dark:text-stone-400' },
  guide: { size: 'pt-0.5 pb-1 text-sm/6', soft: 'text-stone-600 dark:text-stone-300' },
  meaning: { size: 'py-2 text-sm/5 italic', soft: 'text-stone-600 dark:text-stone-300' },
};

const CardRow = memo(function CardRow({
  seg,
  role,
  speaker,
  current,
  playable,
  dimmed,
  guide,
  guideLang,
  onSelect,
}: {
  seg: Segment;
  role: CardRole;
  /** the name to show before the text */
  speaker?: string | null;
  current: boolean;
  playable: boolean;
  /** not read in this reading mode */
  dimmed: boolean;
  guide?: string;
  guideLang?: string;
  onSelect: (id: string) => void;
}) {
  const { size, soft } = CARD_LINE[role];
  const plain = current || dimmed;
  return (
    <li data-seg-id={seg.id}>
      {/* pl-[3px]: with the card's border and padding, badges line up with those outside cards. */}
      <button
        type="button"
        onClick={() => onSelect(seg.id)}
        aria-current={current ? 'true' : undefined}
        aria-label={`${playable ? 'Play from' : 'Start near'}: ${guide ?? seg.text}`}
        title={dimmed ? 'Not in this mode' : undefined}
        className={`flex w-full items-start gap-2 rounded-lg border-l-4 pr-2 pl-[3px] text-left transition-colors ${size} ${
          current
            ? 'border-signal bg-highlight/60 text-ink dark:bg-highlight/90'
            : 'border-transparent hover:bg-metro/10 dark:hover:bg-metro-light/10'
        } ${dimmed && !current ? 'opacity-70' : ''}`}
      >
        {role === 'phrase' || role === 'meaning' ? (
          <span className={`flex shrink-0 not-italic ${role === 'phrase' ? 'mt-0.5' : ''}`}>
            <LangBadge lang={seg.lang} />
          </span>
        ) : (
          <span className="w-7 shrink-0" /> // as wide as a badge
        )}
        <span className="min-w-0 flex-1">
          {speaker && (
            <span className={`mr-1 text-xs font-semibold ${plain ? '' : 'text-metro dark:text-metro-light'}`}>{speaker}:</span>
          )}
          {guide && (
            <span lang={guideLang} className="mr-2 text-base/6 font-medium">
              {guide}
            </span>
          )}
          <span
            lang={role === 'phrase' || role === 'meaning' ? seg.lang : undefined}
            className={guide ? `text-xs ${plain ? '' : 'text-stone-600 dark:text-stone-400'}` : plain ? '' : soft}
          >
            {seg.text}
          </span>
        </span>
      </button>
    </li>
  );
});

/** A phrase with its pronunciation and meaning. Each line is still its own button. */
function PhraseCard({
  lines,
  named,
  currentId,
  playableIds,
  guides,
  guideLang,
  onSelect,
}: {
  lines: CardLine[];
  /** the speaker's name is right above the card, so the card does not repeat it */
  named: boolean;
  currentId: string | null;
  playableIds: ReadonlySet<string>;
  guides: Readonly<Record<string, string>>;
  guideLang?: string;
  onSelect: (id: string) => void;
}) {
  // A guide that is not read aloud belongs to its phrase, so it is dimmed only together with it.
  const phraseRead = lines.some((l) => l.role === 'phrase' && playableIds.has(l.seg.id));
  return (
    // Not positioned (no `relative`): auto-scroll needs offsetTop to count from the scroll box.
    <li
      data-card
      className="mt-1 rounded-xl border border-metro/20 bg-metro-soft/60 bg-clip-padding p-1 first:mt-0 dark:border-metro-light/28 dark:bg-metro-light/10 [&+li]:mt-1"
    >
      <ol>
        {lines.map(({ seg, role }, i) => {
          const playable = playableIds.has(seg.id);
          return (
            <CardRow
              key={seg.id}
              seg={seg}
              role={role}
              speaker={i === 0 && !named ? seg.speaker : null}
              current={seg.id === currentId}
              playable={playable}
              dimmed={!playable && !(role === 'guide' && phraseRead)}
              guide={guides[seg.id]}
              guideLang={guideLang}
              onSelect={onSelect}
            />
          );
        })}
      </ol>
    </li>
  );
}

/** The page's script: every segment in reading order, click to play from one. */
export function ScriptPanel({ script, loading, currentId, playableIds, readPhonetics, onSelect }: Props) {
  const listRef = useRef<HTMLDivElement>(null);
  const overrides = useSpeakers((s) => s.overrides);
  const book = usePlayer((s) => s.book);
  const { script: guideScript, guides, error: guideError } = usePageGuides(book, script);

  const items = useMemo(() => groupSegments(script?.segments ?? []), [script]);
  const guideLang = guideScript === 'book' ? undefined : guideScript;

  // Scroll only this panel (never the window) to keep the current line visible, with its whole card if that fits.
  useEffect(() => {
    const box = listRef.current;
    if (!box || !currentId) return;
    const line = box.querySelector<HTMLElement>(`[data-seg-id="${CSS.escape(currentId)}"]`);
    if (!line) return;
    const card = line.closest<HTMLElement>('[data-card]');
    const item = card && card.offsetHeight <= box.clientHeight ? card : line;
    const top = item.offsetTop;
    const bottom = top + item.offsetHeight;
    if (top >= box.scrollTop && bottom <= box.scrollTop + box.clientHeight) return;
    const smooth = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    // A third down the panel, or higher if the end would not fit below that.
    const above = Math.max(0, Math.min(box.clientHeight / 3, box.clientHeight - item.offsetHeight));
    box.scrollTo({ top: Math.max(0, top - above), behavior: smooth ? 'smooth' : 'auto' });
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
        {items.map((item, i) => {
          if (item.type === 'card') {
            const above = items[i - 1];
            return (
              <PhraseCard
                key={item.lines[0]!.seg.id}
                lines={item.lines}
                named={above?.type === 'line' && above.seg.kind === 'speaker'}
                currentId={currentId}
                playableIds={playableIds}
                guides={guides}
                guideLang={guideLang}
                onSelect={onSelect}
              />
            );
          }
          const { seg } = item;
          return (
            <Row
              key={seg.id}
              seg={seg}
              gender={seg.kind === 'speaker' ? effectiveGender(seg.speaker ?? seg.text, seg.gender, overrides) : null}
              current={seg.id === currentId}
              playable={playableIds.has(seg.id)}
              readPhonetics={readPhonetics}
              guide={guides[seg.id]}
              guideLang={guideLang}
              onSelect={onSelect}
            />
          );
        })}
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
