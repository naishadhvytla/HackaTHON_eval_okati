/** Two lenses that overlap: where both see the same, the result is reliable. */
export function Mark({ className = "h-7 w-11" }: { className?: string }) {
  return (
    <svg viewBox="0 0 44 28" aria-hidden="true" className={className}>
      <circle cx="15" cy="14" r="12" className="fill-none stroke-reading-a" strokeWidth="3.5" />
      <circle cx="29" cy="14" r="12" className="fill-none stroke-reading-b" strokeWidth="3.5" />
    </svg>
  );
}
