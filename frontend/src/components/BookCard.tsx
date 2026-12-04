import type { Book } from '../types';
import { languageName } from '../player/voices';
import { BookIcon, TrashIcon } from './Icons';

type Props = { book: Book; onOpen: () => void; onDelete: () => void };

function formatDate(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
}

export function BookCard({ book, onOpen, onDelete }: Props) {
  const date = formatDate(book.created_at);
  return (
    <li className="group flex items-stretch overflow-hidden rounded-2xl border border-line bg-white shadow-sm transition-shadow hover:shadow-md dark:border-night-3 dark:bg-night-2">
      <button
        type="button"
        onClick={onOpen}
        className="flex min-h-11 flex-1 items-center gap-4 p-4 text-left focus-visible:-outline-offset-3"
        aria-label={`Open ${book.title}`}
      >
        <span className="inline-flex size-12 shrink-0 items-center justify-center rounded-xl bg-metro text-white dark:bg-metro-light dark:text-night">
          <BookIcon />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate font-display text-lg font-bold text-metro dark:text-metro-light">{book.title}</span>
          <span className="block truncate text-sm text-stone-600 dark:text-stone-400">
            {book.pages} {book.pages === 1 ? 'page' : 'pages'} · {languageName(book.target_lang)} for {languageName(book.base_lang)} speakers
            {date && ` · added ${date}`}
          </span>
        </span>
      </button>
      <button
        type="button"
        onClick={onDelete}
        className="icon-btn m-2 self-center text-stone-500 hover:bg-red-50 hover:text-signal dark:text-stone-400 dark:hover:bg-red-950 dark:hover:text-red-300"
        aria-label={`Delete ${book.title}`}
      >
        <TrashIcon size={20} />
      </button>
    </li>
  );
}
