import type { ReactNode } from 'react';

type Props = { left?: ReactNode; right?: ReactNode; title?: string };

/** Sticky top bar with the app name. Its height is --header-h (see index.css). */
export function AppHeader({ left, right, title }: Props) {
  return (
    <header className="sticky top-0 z-30 h-(--header-h) bg-metro text-white shadow-md">
      <div className="mx-auto flex h-full max-w-7xl items-center gap-2 px-2 sm:px-4">
        {left}
        <a
          href="#/"
          className="flex min-h-11 shrink-0 items-center gap-2 rounded-md px-1 font-display text-xl font-bold tracking-wide focus-visible:outline-white"
        >
          <svg width="26" height="26" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
            <rect width="32" height="32" rx="7" fill="#fff" fillOpacity="0.14" />
            <path d="M9 7h10l5 5v13H9z" fill="#f5f4ef" />
            <path d="M14 14v8l6-4z" fill="#e2362c" />
          </svg>
          <span className={title ? 'hidden sm:inline' : ''}>PDF Audio Tutor</span>
        </a>
        {title && (
          <>
            <span className="hidden text-white/40 sm:inline" aria-hidden="true">
              /
            </span>
            <h1 className="min-w-0 flex-1 truncate font-sans text-base font-medium text-white/90">{title}</h1>
          </>
        )}
        {!title && <div className="flex-1" />}
        {right}
      </div>
    </header>
  );
}
