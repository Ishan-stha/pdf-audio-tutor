import { useEffect } from 'react';
import { nextPage, nextSegment, prevPage, prevSegment, stepSpeed, togglePlay } from '../player/engine';

function isTypingTarget(el: EventTarget | null): boolean {
  if (!(el instanceof HTMLElement)) return false;
  if (el.isContentEditable) return true;
  return el.closest('input, textarea, select, [contenteditable="true"]') !== null;
}

/**
 * Reader shortcuts (ignored while typing or when a dialog is open):
 * Space play/pause, Left/Right previous/next line, PageUp/PageDown previous/next page, +/- speed.
 */
export function useKeyboardShortcuts(enabled: boolean): void {
  useEffect(() => {
    if (!enabled) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return;
      if (isTypingTarget(e.target)) return;
      if (document.querySelector('dialog[open]')) return;
      const onButton = e.target instanceof HTMLElement && e.target.closest('button, a, summary') !== null;

      switch (e.key) {
        case ' ':
        case 'Spacebar':
          // A focused button handles Space itself (activating it); don't double-toggle.
          if (onButton) return;
          e.preventDefault();
          togglePlay();
          break;
        case 'ArrowLeft':
          e.preventDefault();
          prevSegment();
          break;
        case 'ArrowRight':
          e.preventDefault();
          nextSegment();
          break;
        case 'PageUp':
          e.preventDefault();
          prevPage();
          break;
        case 'PageDown':
          e.preventDefault();
          nextPage();
          break;
        case '+':
        case '=':
          e.preventDefault();
          stepSpeed(1);
          break;
        case '-':
        case '_':
          e.preventDefault();
          stepSpeed(-1);
          break;
        default:
          break;
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [enabled]);
}
