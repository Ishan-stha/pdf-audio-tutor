/** Shapes returned by the FastAPI backend. Keep in sync with backend/app. */

export type Book = {
  id: string;
  title: string;
  filename: string;
  pages: number;
  base_lang: string;
  target_lang: string;
  created_at: string;
};

export type Kind = 'text' | 'heading' | 'phonetic' | 'speaker';

export type Gender = 'm' | 'f';

export type Rect = [number, number, number, number];

export type Segment = {
  /** e.g. "p12-5", unique within the book */
  id: string;
  /** what to speak */
  text: string;
  /** ISO 639-1: 'en', 'fr', ... */
  lang: string;
  kind: Kind;
  style: 'regular' | 'bold' | 'italic' | 'bolditalic';
  /** dialogue character this line belongs to */
  speaker: string | null;
  gender: Gender | null;
  /** x0,y0,x1,y1 in PDF points, top-left origin (pdf.js viewport coords at scale 1) */
  rects: Rect[];
  block: number;
  /**
   * Neighbouring segments with the same number are one phrase card (phrase, pronunciation, meaning).
   * Unique on the page; null or missing (older server): no card.
   */
  group?: number | null;
};

export type Speaker = { name: string; gender: Gender | null; reason: string | null };

export type PageScript = {
  page: number;
  width: number;
  height: number;
  source: 'text' | 'ocr' | 'none';
  needs_ocr: boolean;
  segments: Segment[];
  speakers: Speaker[];
  end_speaker: string | null;
};

/** Which segments the player reads. */
export type ReadingMode = 'all' | 'target' | 'base';
