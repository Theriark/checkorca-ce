import { strings } from '../../strings';

export interface EmptyValueProps {
  /** The muted style of the place it sits in (a table cell or a summary). */
  readonly className?: string;
}

/** An empty field: a dash on screen, "None" for a screen reader, never the
 *  word None in the layout. */
export function EmptyValue({ className = 'co-cell-muted' }: EmptyValueProps) {
  return (
    <span className={className} data-empty="">
      <span aria-hidden="true">{strings.common.emptyValue}</span>
      <span className="sr-only">{strings.common.none}</span>
    </span>
  );
}
