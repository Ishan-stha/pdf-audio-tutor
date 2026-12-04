import { useEffect, useState } from 'react';
import type { PDFDocumentProxy } from 'pdfjs-dist';
import { loadPdf } from '../pdf';

type PdfState = { doc: PDFDocumentProxy | null; error: string | null; loading: boolean };

/** Load a PDF with pdf.js; the document is destroyed when the URL changes or on unmount. */
export function usePdfDocument(url: string | null): PdfState & { retry: () => void } {
  const [state, setState] = useState<PdfState>({ doc: null, error: null, loading: Boolean(url) });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!url) return;
    let cancelled = false;
    setState({ doc: null, error: null, loading: true });
    const task = loadPdf(url);
    task.promise.then(
      (doc) => {
        if (!cancelled) setState({ doc, error: null, loading: false });
      },
      (err: unknown) => {
        if (cancelled) return;
        const name = err instanceof Error ? err.name : '';
        const message =
          name === 'InvalidPDFException'
            ? 'This file is not a valid PDF.'
            : name === 'PasswordException'
              ? 'This PDF is password protected.'
              : name === 'ResponseException' || name === 'MissingPDFException'
                ? 'Could not download the PDF from the server.'
                : 'Could not open the PDF.';
        setState({ doc: null, error: message, loading: false });
      },
    );
    return () => {
      cancelled = true;
      void task.destroy();
    };
  }, [url, attempt]);

  return { ...state, retry: () => setAttempt((n) => n + 1) };
}
