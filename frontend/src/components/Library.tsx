import { useCallback, useEffect, useState } from 'react';
import { askAnalyticsAgain, track, useAnalytics } from '../analytics';
import { deleteBook, errorMessage, listBooks, loadSampleBook } from '../api';
import { forgetPosition } from '../player/storage';
import { useServer } from '../server';
import type { Book } from '../types';
import { BookCard } from './BookCard';
import { ConfirmDialog } from './ConfirmDialog';
import { AlertIcon, SpeakerIcon, Spinner } from './Icons';
import { UploadDropzone } from './UploadDropzone';

type Props = { onOpen: (bookId: string) => void };

/** Public demo only: what happens to an uploaded PDF. */
function UploadPrivacy() {
  const { hosted, keep_hours: hours } = useServer();
  if (!hosted) return null;
  return (
    <p className="mt-3 text-sm text-stone-600 dark:text-stone-300">
      Your PDF is sent to the demo server to be read. Only this browser can open it, and it is deleted after {hours} hours
      without use. Please upload only PDFs you are allowed to use, and nothing confidential.
    </p>
  );
}

/** Public demo only: source code, credits and the analytics choice. */
function DemoFooter() {
  const { hosted, source_url: url, ga_id: gaId } = useServer();
  const choice = useAnalytics((s) => s.choice);
  if (!hosted) return null;
  const link = 'text-metro underline underline-offset-2 dark:text-metro-light';
  return (
    <footer className="mt-12 border-t border-line pt-4 text-sm text-stone-600 dark:border-night-3 dark:text-stone-300">
      Free and open source:{' '}
      <a className={link} href={url} target="_blank" rel="noreferrer">
        source code
      </a>
      . Run it on your own computer for longer books and no limits. Reads PDFs with PyMuPDF (AGPL) and speaks with Piper;{' '}
      <a className={link} href={`${url}/blob/main/docs/voices.md`} target="_blank" rel="noreferrer">
        voice credits and licences
      </a>
      .
      {gaId && choice && (
        <p className="mt-2">
          Google Analytics is {choice === 'granted' ? 'on' : 'off'} for this browser.{' '}
          <button type="button" className={`${link} cursor-pointer`} onClick={askAnalyticsAgain}>
            Change
          </button>
        </p>
      )}
    </footer>
  );
}

export function Library({ onOpen }: Props) {
  const [books, setBooks] = useState<Book[] | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [sampleBusy, setSampleBusy] = useState(false);
  const [sampleError, setSampleError] = useState<string | null>(null);
  const [toDelete, setToDelete] = useState<Book | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setListError(null);
    try {
      setBooks(await listBooks());
    } catch (err) {
      setListError(errorMessage(err));
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function trySample() {
    setSampleBusy(true);
    setSampleError(null);
    try {
      const book = await loadSampleBook();
      track('sample_opened');
      onOpen(book.id);
    } catch (err) {
      setSampleError(errorMessage(err));
      setSampleBusy(false);
    }
  }

  async function confirmDelete() {
    if (!toDelete) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteBook(toDelete.id);
      forgetPosition(toDelete.id);
      setBooks((list) => list?.filter((b) => b.id !== toDelete.id) ?? null);
      setToDelete(null);
    } catch (err) {
      setDeleteError(errorMessage(err));
    } finally {
      setDeleting(false);
    }
  }

  return (
    <main className="mx-auto w-full max-w-3xl px-4 pt-6 pb-16 sm:pt-10">
      <section aria-labelledby="intro-title" className="mb-8">
        <h1 id="intro-title" className="text-3xl font-bold text-metro sm:text-4xl dark:text-metro-light">
          Hear your textbook, line by line
        </h1>
        <p className="mt-2 max-w-2xl text-stone-600 dark:text-stone-300">
          Upload a PDF language textbook. Every line is read aloud with the right voice: French in French, English in
          English, and each dialogue character with their own voice, while the page highlights where you are.
        </p>
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <button type="button" className="btn btn-primary" onClick={() => void trySample()} disabled={sampleBusy}>
            {sampleBusy ? <Spinner size={18} /> : <SpeakerIcon size={18} />}
            {sampleBusy ? 'Preparing the sample…' : 'Try the sample lesson'}
          </button>
          <span className="text-sm text-stone-500 dark:text-stone-400">A short, copyright-free French lesson.</span>
        </div>
        {sampleError && (
          <p role="alert" className="mt-3 flex items-start gap-2 text-sm text-red-800 dark:text-red-300">
            <AlertIcon size={18} className="mt-0.5 shrink-0" />
            {sampleError}
          </p>
        )}
      </section>

      <section aria-label="Upload a PDF" className="mb-10">
        <UploadDropzone
          onUploaded={(book) => {
            track('pdf_uploaded');
            onOpen(book.id);
          }}
        />
        <UploadPrivacy />
      </section>

      <section aria-labelledby="library-title">
        <div className="mb-3 flex items-center justify-between">
          <h2 id="library-title" className="text-2xl font-bold">
            Your library
          </h2>
          {books && books.length > 0 && (
            <span className="text-sm text-stone-500 dark:text-stone-400">
              {books.length} {books.length === 1 ? 'book' : 'books'}
            </span>
          )}
        </div>

        {listError ? (
          <div role="alert" className="rounded-2xl border border-signal/30 bg-red-50 p-4 text-sm text-red-900 dark:bg-red-950 dark:text-red-100">
            <p className="flex items-start gap-2">
              <AlertIcon size={18} className="mt-0.5 shrink-0" />
              {listError}
            </p>
            <button type="button" className="btn btn-secondary mt-3" onClick={() => void refresh()}>
              Try again
            </button>
          </div>
        ) : books === null ? (
          <p className="flex items-center gap-2 text-stone-500 dark:text-stone-400">
            <Spinner size={18} /> Loading your books…
          </p>
        ) : books.length === 0 ? (
          <p className="rounded-2xl border border-line bg-white p-6 text-center text-stone-600 dark:border-night-3 dark:bg-night-2 dark:text-stone-300">
            No books yet. Upload a PDF above, or try the sample lesson.
          </p>
        ) : (
          <ul className="flex flex-col gap-3">
            {books.map((book) => (
              <BookCard
                key={book.id}
                book={book}
                onOpen={() => onOpen(book.id)}
                onDelete={() => {
                  setDeleteError(null);
                  setToDelete(book);
                }}
              />
            ))}
          </ul>
        )}
      </section>

      <DemoFooter />

      <ConfirmDialog
        open={toDelete !== null}
        title="Delete this book?"
        confirmLabel="Delete"
        danger
        busy={deleting}
        onCancel={() => setToDelete(null)}
        onConfirm={() => void confirmDelete()}
      >
        <p>
          <strong>{toDelete?.title}</strong> and its saved reading position will be removed from your library. This
          cannot be undone.
        </p>
        {deleteError && (
          <p role="alert" className="mt-3 text-red-800 dark:text-red-300">
            {deleteError}
          </p>
        )}
      </ConfirmDialog>
    </main>
  );
}
