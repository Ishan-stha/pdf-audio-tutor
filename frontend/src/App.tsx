import { lazy, Suspense, useEffect, useState } from 'react';
import { AppHeader } from './components/AppHeader';
import { Library } from './components/Library';
import { Notices } from './components/Notices';
import { Spinner } from './components/Icons';

// The reader pulls in pdf.js, so load it only when a book is opened.
const Reader = lazy(() => import('./components/Reader').then((m) => ({ default: m.Reader })));

type Route = { name: 'library' } | { name: 'reader'; bookId: string };

/** Tiny hash router: #/ is the library, #/book/<id> opens a book. */
function parseHash(hash: string): Route {
  const m = /^#\/book\/([^/?#]+)/.exec(hash);
  if (m?.[1]) return { name: 'reader', bookId: decodeURIComponent(m[1]) };
  return { name: 'library' };
}

export default function App() {
  const [route, setRoute] = useState<Route>(() => parseHash(window.location.hash));

  useEffect(() => {
    const onHash = () => {
      setRoute(parseHash(window.location.hash));
      window.scrollTo(0, 0);
    };
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  const openBook = (id: string) => {
    window.location.hash = `#/book/${encodeURIComponent(id)}`;
  };
  const backToLibrary = () => {
    window.location.hash = '#/';
  };

  return (
    <>
      <a
        href="#main-content"
        className="sr-only z-50 rounded-lg bg-white px-4 py-2 text-metro focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
        onClick={(e) => {
          e.preventDefault();
          document.querySelector<HTMLElement>('main')?.focus();
        }}
      >
        Skip to content
      </a>
      {route.name === 'reader' ? (
        <Suspense
          fallback={
            <div className="flex items-center justify-center gap-2 py-24 text-stone-500 dark:text-stone-400">
              <Spinner /> Opening reader…
            </div>
          }
        >
          <Reader key={route.bookId} bookId={route.bookId} onBack={backToLibrary} />
        </Suspense>
      ) : (
        <>
          <AppHeader />
          <Library onOpen={openBook} />
        </>
      )}
      <Notices />
    </>
  );
}
