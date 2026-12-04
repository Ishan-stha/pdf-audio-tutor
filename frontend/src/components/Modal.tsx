import { useEffect, useId, useRef, type ReactNode } from 'react';
import { CloseIcon } from './Icons';

type ModalProps = {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  /** Tailwind max-width class */
  width?: string;
  role?: 'dialog' | 'alertdialog';
};

/** Accessible modal built on the native <dialog> element (focus trap and Escape for free). */
export function Modal({ open, title, onClose, children, footer, width = 'max-w-lg', role = 'dialog' }: ModalProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  return (
    <dialog
      ref={ref}
      role={role}
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => {
        // Click on the backdrop (outside the panel) closes.
        if (e.target === e.currentTarget) onClose();
      }}
      className={`m-auto w-[calc(100%-1.5rem)] ${width} rounded-2xl bg-white p-0 text-ink shadow-2xl dark:bg-night-2 dark:text-stone-100`}
    >
      {open && (
        <div className="flex max-h-[85vh] flex-col">
          <div className="flex items-center justify-between gap-4 border-b border-line px-5 py-3 dark:border-night-3">
            <h2 id={titleId} className="text-xl font-bold text-metro dark:text-metro-light">
              {title}
            </h2>
            <button type="button" className="icon-btn" onClick={onClose} aria-label="Close dialog">
              <CloseIcon />
            </button>
          </div>
          <div className="overflow-y-auto px-5 py-4">{children}</div>
          {footer && (
            <div className="flex flex-wrap justify-end gap-2 border-t border-line px-5 py-3 dark:border-night-3">
              {footer}
            </div>
          )}
        </div>
      )}
    </dialog>
  );
}
