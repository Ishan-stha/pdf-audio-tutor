import { GlobalWorkerOptions, getDocument } from 'pdfjs-dist';
import type { PDFDocumentLoadingTask } from 'pdfjs-dist';
import { SESSION_HEADERS } from './server';
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';

GlobalWorkerOptions.workerSrc = workerUrl;

export function loadPdf(url: string): PDFDocumentLoadingTask {
  return getDocument({ url, httpHeaders: { ...SESSION_HEADERS } });
}
