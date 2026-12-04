import { memo } from 'react';
import type { Segment } from '../types';

type Props = {
  segments: Segment[];
  /** CSS pixels per PDF point */
  scale: number;
  currentId: string | null;
  playable: ReadonlySet<string>;
  onSelect: (segmentId: string) => void;
};

const PAD = 2;

/**
 * Clickable boxes over the rendered page. The current segment is highlighted;
 * the others show a faint outline on hover. Keyboard users get the same
 * actions through the script panel, so these boxes are not tab stops.
 */
export const SegmentOverlay = memo(function SegmentOverlay({ segments, scale, currentId, playable, onSelect }: Props) {
  return (
    <div className="absolute inset-0" aria-hidden="true">
      {segments.map((seg) => {
        const isCurrent = seg.id === currentId;
        const clickable = playable.has(seg.id) || seg.kind === 'speaker';
        return seg.rects.map(([x0, y0, x1, y1], i) => (
          <div
            key={`${seg.id}-${i}`}
            data-current={isCurrent || undefined}
            title={clickable ? 'Read from here' : undefined}
            onClick={clickable ? () => onSelect(seg.id) : undefined}
            className={`absolute rounded-[3px] transition-colors duration-150 ${
              isCurrent
                ? 'bg-highlight/70 mix-blend-multiply ring-2 ring-highlight'
                : clickable
                  ? 'cursor-pointer hover:bg-metro/5 hover:ring-1 hover:ring-metro/40'
                  : ''
            }`}
            style={{
              left: x0 * scale - PAD,
              top: y0 * scale - PAD,
              width: Math.max(0, (x1 - x0) * scale) + PAD * 2,
              height: Math.max(0, (y1 - y0) * scale) + PAD * 2,
            }}
          />
        ));
      })}
    </div>
  );
});
