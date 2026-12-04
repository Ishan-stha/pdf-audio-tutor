import { useEffect, useId, useState } from 'react';

type Props = { page: number; pages: number; onJump: (page: number) => void };

/** "Page [n] of N": type a number and press Enter (or leave the field) to jump. */
export function PageJump({ page, pages, onJump }: Props) {
  const id = useId();
  const [value, setValue] = useState(String(page + 1));
  useEffect(() => setValue(String(page + 1)), [page]);

  function commit() {
    const n = Number.parseInt(value, 10);
    if (Number.isFinite(n) && n >= 1 && n <= pages) {
      if (n - 1 !== page) onJump(n - 1);
      setValue(String(n));
    } else {
      setValue(String(page + 1));
    }
  }

  return (
    <form
      className="flex items-center gap-1 text-sm whitespace-nowrap sm:gap-1.5"
      onSubmit={(e) => {
        e.preventDefault();
        commit();
      }}
    >
      <label htmlFor={id} className="hidden sm:inline">
        Page
      </label>
      <input
        id={id}
        type="number"
        inputMode="numeric"
        min={1}
        max={pages}
        value={value}
        onChange={(e) => setValue(e.target.value)}
        onBlur={commit}
        onFocus={(e) => e.target.select()}
        aria-label={`Page number, 1 to ${pages}`}
        className="field w-12 [appearance:textfield] sm:w-16 px-2 text-center [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
      />
      <span aria-hidden="true">of {pages}</span>
    </form>
  );
}
