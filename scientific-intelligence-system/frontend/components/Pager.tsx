/** Previous / next navigation for both counted pages and pages read one row ahead. */
export function Pager({ label, noun, order, offset, shown, total, size, hasNext, busy, onMove }: {
  label: string; noun: string; order: string; offset: number; shown: number; size: number;
  total?: number; hasNext?: boolean; busy?: boolean; onMove: (offset: number) => void;
}) {
  const next = total === undefined ? hasNext : offset + shown < total;
  if (!next && offset === 0) return null;
  return (
    <nav aria-label={label} className="row">
      <span className="small muted" aria-live="polite">
        {noun} {offset + 1} to {offset + shown}{total === undefined ? "" : ` of ${total}`}, {order}
      </span>
      <button className="linkish" type="button" disabled={busy || offset === 0}
        onClick={() => onMove(Math.max(0, offset - size))}>Previous page</button>
      <button className="linkish" type="button" disabled={busy || !next}
        onClick={() => onMove(offset + size)}>Next page</button>
    </nav>
  );
}
