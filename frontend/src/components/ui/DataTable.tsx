/**
 * DataTable: sticky header, density switch, click-to-sort columns and saved
 * views (sort plus density under a name, kept in localStorage per table).
 * Loading, empty and error states are designed, never a blank table. On a
 * phone (CARD_LAYOUT_QUERY), and wherever the table's minimum width does not
 * fit its frame (an icon-rail tablet), the rows become cards: the title and
 * the state on the first line, the other fields as labelled lines under it,
 * and a sort select in place of the column headers. No column is ever cut.
 */
import { ArrowDown, ArrowUp, ArrowUpDown, Bookmark, Trash2 } from 'lucide-react';
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';

import { useMediaQuery } from '../../lib/useBoxWidth';
import { fill } from '../../lib/format';
import { strings } from '../../strings';
import { Button } from './Button';
import { Dialog } from './Dialog';
import { EmptyState } from './EmptyState';
import { ErrorState } from './ErrorState';
import { Input } from './Input';
import { Select } from './Select';
import { Skeleton } from './Skeleton';
import {
  CARD_LAYOUT_QUERY,
  DEFAULT_VIEW_ID,
  cardSlot,
  isEmptyCell,
  readSavedViews,
  sortRows,
  writeSavedViews,
  type DataTableColumn,
  type Density,
  type SavedView,
  type SortDirection,
} from './dataTableUtils';
import './ui.css';

export type { CardSlot, DataTableColumn, Density, SavedView, SortDirection } from './dataTableUtils';

const NO_SORT = 'none';

export interface DataTableProps<Row> {
  /** Stable id: namespaces the saved views in localStorage. */
  readonly tableId: string;
  readonly caption: string;
  readonly columns: readonly DataTableColumn<Row>[];
  readonly rows: readonly Row[];
  readonly getRowId: (row: Row) => string;
  readonly loading?: boolean;
  readonly error?: unknown;
  readonly onRetry?: () => void;
  /** The retry is running: the button shows it is busy. */
  readonly retrying?: boolean;
  readonly emptyTitle?: ReactNode;
  readonly emptyDescription?: ReactNode;
  readonly emptyAction?: ReactNode;
  readonly defaultSort?: { readonly column: string; readonly direction: SortDirection };
  readonly defaultDensity?: Density;
  /** Content left of the density and views controls (search, filters). */
  readonly toolbar?: ReactNode;
  /** Rows the skeleton shows while loading. */
  readonly skeletonRows?: number;
  readonly onRowClick?: (row: Row) => void;
  /** The table's minimum width in pixels: below it the wrap scrolls
   *  sideways instead of squeezing the columns to one word per line. */
  readonly minWidth?: number;
  /** The saved views and density controls; off for a small read-only table. */
  readonly controls?: boolean;
  readonly className?: string;
}

export function DataTable<Row>({
  tableId,
  caption,
  columns,
  rows,
  getRowId,
  loading = false,
  error,
  onRetry,
  retrying = false,
  emptyTitle,
  emptyDescription,
  emptyAction,
  defaultSort,
  defaultDensity = 'comfortable',
  toolbar,
  skeletonRows = 6,
  onRowClick,
  minWidth,
  controls = true,
  className,
}: DataTableProps<Row>) {
  const phone = useMediaQuery(CARD_LAYOUT_QUERY);
  const frameWidth = useFrameWidth();
  const scrollRef = useRef<HTMLDivElement>(null);
  // The width the table needs: its minimum, raised to what the rendered
  // columns took when they did not fit (long addresses, many chips).
  const [needed, setNeeded] = useState(minWidth ?? 0);
  const cards = phone || (frameWidth.width > 0 && frameWidth.width < needed);
  const [sortColumn, setSortColumn] = useState<string | null>(defaultSort?.column ?? null);
  const [sortDirection, setSortDirection] = useState<SortDirection>(defaultSort?.direction ?? 'asc');
  const [density, setDensity] = useState<Density>(defaultDensity);
  const [views, setViews] = useState<readonly SavedView[]>(() => readSavedViews(tableId));
  const [activeView, setActiveView] = useState<string>(DEFAULT_VIEW_ID);
  const [saveOpen, setSaveOpen] = useState(false);
  const [viewName, setViewName] = useState('');
  const [viewNameError, setViewNameError] = useState<string | null>(null);
  const nameRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    writeSavedViews(tableId, views);
  }, [tableId, views]);

  const column = columns.find((item) => item.id === sortColumn);
  const sorted = useMemo(() => sortRows(rows, column, sortDirection), [rows, column, sortDirection]);

  const toggleSort = useCallback(
    (id: string) => {
      setActiveView(DEFAULT_VIEW_ID);
      if (sortColumn !== id) {
        setSortColumn(id);
        setSortDirection('asc');
        return;
      }
      setSortDirection((current) => (current === 'asc' ? 'desc' : 'asc'));
    },
    [sortColumn],
  );

  const applyView = useCallback(
    (id: string) => {
      setActiveView(id);
      if (id === DEFAULT_VIEW_ID) {
        setSortColumn(defaultSort?.column ?? null);
        setSortDirection(defaultSort?.direction ?? 'asc');
        setDensity(defaultDensity);
        return;
      }
      const view = views.find((item) => item.id === id);
      if (view) {
        setSortColumn(view.sortColumn);
        setSortDirection(view.sortDirection);
        setDensity(view.density);
      }
    },
    [defaultDensity, defaultSort, views],
  );

  const saveView = useCallback(() => {
    const name = viewName.trim();
    if (!name) {
      setViewNameError(strings.table.viewName);
      return;
    }
    const id = `${Date.now()}`;
    setViews((current) => [...current, { id, name, sortColumn, sortDirection, density }]);
    setActiveView(id);
    setViewName('');
    setViewNameError(null);
    setSaveOpen(false);
  }, [density, sortColumn, sortDirection, viewName]);

  const deleteView = useCallback(() => {
    setViews((current) => current.filter((item) => item.id !== activeView));
    applyView(DEFAULT_VIEW_ID);
  }, [activeView, applyView]);

  const viewOptions = [
    { value: DEFAULT_VIEW_ID, label: strings.table.defaultView },
    ...views.map((view) => ({ value: view.id, label: view.name })),
  ];

  const sortOptions = [
    { value: NO_SORT, label: strings.table.asListed },
    ...columns
      .filter((item) => item.sortValue)
      .flatMap((item) => {
        const label = typeof item.header === 'string' ? item.header : (item.cardLabel ?? item.id);
        return [
          { value: `${item.id}:asc`, label: fill(strings.table.sortOption, { column: label, direction: strings.table.ascending }) },
          { value: `${item.id}:desc`, label: fill(strings.table.sortOption, { column: label, direction: strings.table.descending }) },
        ];
      }),
  ];
  const hasSortable = sortOptions.length > 1;
  const sortValue = sortColumn ? `${sortColumn}:${sortDirection}` : NO_SORT;
  const chooseSort = (value: string) => {
    setActiveView(DEFAULT_VIEW_ID);
    if (value === NO_SORT) {
      setSortColumn(null);
      setSortDirection('asc');
      return;
    }
    const [id, direction] = value.split(':');
    setSortColumn(id ?? null);
    setSortDirection(direction === 'desc' ? 'desc' : 'asc');
  };

  const rowKeyDown = (row: Row) => (event: KeyboardEvent<HTMLElement>) => {
    // Keys pressed inside a cell control (a button or link in the row) are
    // left to that control.
    if (onRowClick && event.target === event.currentTarget && (event.key === 'Enter' || event.key === ' ')) {
      event.preventDefault();
      onRowClick(row);
    }
  };

  const classes = ['co-table-wrap', `co-table-wrap--${density}`];
  if (cards) {
    classes.push('co-table-wrap--cards');
  }
  if (className) {
    classes.push(className);
  }

  const hasRows = sorted.length > 0;
  const showBody = !loading && !error && hasRows;

  useLayoutEffect(() => {
    const scroll = scrollRef.current;
    if (cards || !scroll || scroll.clientWidth === 0) {
      return;
    }
    // A table wider than its frame would cut a column: remember the width it
    // needs, so the cards take over until the frame is that wide.
    if (scroll.scrollWidth > scroll.clientWidth + 1) {
      setNeeded((current) => Math.max(current, scroll.scrollWidth + (scroll.offsetWidth - scroll.clientWidth)));
    }
  }, [cards, sorted, columns, density, frameWidth.width]);

  const viewControls = controls ? (
    <>
      <Select label={strings.table.views} hideLabel size="sm" options={viewOptions} value={activeView} onValueChange={applyView} />
      {activeView !== DEFAULT_VIEW_ID && (
        <Button size="sm" variant="ghost" iconOnly iconStart={<Trash2 size={16} />} onClick={deleteView}>
          {strings.table.deleteView}
        </Button>
      )}
      <Button size="sm" variant="secondary" iconStart={<Bookmark size={16} />} onClick={() => setSaveOpen(true)}>
        {strings.table.saveView}
      </Button>
      {/* Cards have one density: the switch is for the table. */}
      {!cards && (
        <div className="co-segmented" role="group" aria-label={strings.table.density}>
          <button type="button" className="co-segmented__option" aria-pressed={density === 'comfortable'} onClick={() => setDensity('comfortable')}>
            {strings.table.comfortable}
          </button>
          <button type="button" className="co-segmented__option" aria-pressed={density === 'compact'} onClick={() => setDensity('compact')}>
            {strings.table.compact}
          </button>
        </div>
      )}
    </>
  ) : null;
  // Cards have no column headers to click: a select sorts them instead.
  const cardSort = cards && hasSortable ? (
    <Select label={strings.table.sortBy} hideLabel size="sm" options={sortOptions} value={sortValue} onValueChange={chooseSort} />
  ) : null;

  const cardList = (
    <div className="co-table__cards">
      {showBody && (
        <ul className="co-cards" aria-label={caption}>
          {sorted.map((row) => (
            <TableCard key={getRowId(row)} row={row} columns={columns} onRowClick={onRowClick} onKeyDown={rowKeyDown(row)} />
          ))}
        </ul>
      )}
      {loading && (
        <>
          <ul className="co-cards" aria-busy="true" aria-label={caption}>
            {Array.from({ length: Math.min(skeletonRows, 4) }, (_, index) => (
              <li key={index} className="co-card-row">
                <div className="co-card-row__head">
                  <Skeleton height={14} width="55%" />
                  <Skeleton height={20} width={72} radius="pill" />
                </div>
                <Skeleton height={12} width="40%" />
              </li>
            ))}
          </ul>
          <p className="sr-only" role="status">
            {strings.states.loading}
          </p>
        </>
      )}
    </div>
  );

  const table = (
    <div ref={scrollRef} className="co-table__scroll">
      <table className="co-table" style={minWidth ? { minWidth } : undefined}>
        <caption className="sr-only">{caption}</caption>
        <thead className="co-table__head">
          <tr>
            {columns.map((item) => {
              const sortable = Boolean(item.sortValue);
              const active = sortColumn === item.id;
              const ariaSort = active ? (sortDirection === 'asc' ? 'ascending' : 'descending') : undefined;
              const SortIcon = active ? (sortDirection === 'asc' ? ArrowUp : ArrowDown) : ArrowUpDown;
              return (
                <th
                  key={item.id}
                  scope="col"
                  className={`co-table__th${item.align === 'end' ? ' co-table__th--end' : ''}`}
                  style={item.width ? { width: item.width } : undefined}
                  aria-sort={ariaSort}
                >
                  {sortable ? (
                    <button type="button" className="co-table__sort" onClick={() => toggleSort(item.id)}>
                      <span>{item.header}</span>
                      <SortIcon className="co-table__sort-icon" size={14} aria-hidden="true" />
                      <span className="sr-only">
                        , {strings.table.sortBy}
                        {active ? `, ${sortDirection === 'asc' ? strings.table.sortedAscending : strings.table.sortedDescending}` : ''}
                      </span>
                    </button>
                  ) : (
                    item.header
                  )}
                </th>
              );
            })}
          </tr>
        </thead>
        {showBody && (
          <tbody>
            {sorted.map((row) => (
              <tr
                key={getRowId(row)}
                className={onRowClick ? 'co-table__row co-table__row--clickable' : 'co-table__row'}
                // A clickable row is also reachable by keyboard: Tab to it,
                // Enter or Space opens it.
                tabIndex={onRowClick ? 0 : undefined}
                onClick={onRowClick ? () => onRowClick(row) : undefined}
                onKeyDown={onRowClick ? rowKeyDown(row) : undefined}
              >
                {columns.map((item) => (
                  <td
                    key={item.id}
                    className={`co-table__td${item.align === 'end' ? ' co-table__td--end' : ''}${item.numeric ? ' tabular' : ''}`}
                  >
                    {item.cell(row)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        )}
        {loading && (
          <tbody aria-busy="true">
            {Array.from({ length: skeletonRows }, (_, rowIndex) => (
              <tr key={rowIndex} className="co-table__row">
                {columns.map((item, columnIndex) => (
                  <td key={item.id} className="co-table__td">
                    <Skeleton height={12} width={columnIndex === 0 ? '70%' : '45%'} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        )}
      </table>
      {loading && (
        <p className="sr-only" role="status">
          {strings.states.loading}
        </p>
      )}
    </div>
  );

  return (
    <div ref={frameWidth.ref} className={classes.join(' ')}>
      {(toolbar || viewControls || cardSort) && (
        <div className="co-table__toolbar">
          {toolbar && <div className="co-table__toolbar-start">{toolbar}</div>}
          {(viewControls || cardSort) && (
            <div className="co-table__toolbar-end">
              {cardSort}
              {viewControls}
            </div>
          )}
        </div>
      )}

      {cards ? cardList : table}

      {!loading && error !== undefined && error !== null && (
        <div className="co-table__state">
          <ErrorState error={error} onRetry={onRetry} retrying={retrying} compact />
        </div>
      )}
      {!loading && !error && !hasRows && (
        <div className="co-table__state">
          <EmptyState
            compact
            title={emptyTitle ?? strings.table.emptyTitle}
            description={emptyDescription ?? strings.table.emptyLead}
            action={emptyAction}
          />
        </div>
      )}

      <Dialog
        open={saveOpen}
        onOpenChange={(open) => {
          setSaveOpen(open);
          if (!open) {
            setViewNameError(null);
          }
        }}
        title={strings.table.saveView}
        description={strings.table.saveViewLead}
        size="sm"
        initialFocusRef={nameRef}
        footer={
          <>
            <Button variant="ghost" onClick={() => setSaveOpen(false)}>
              {strings.common.cancel}
            </Button>
            <Button variant="primary" onClick={saveView}>
              {strings.common.save}
            </Button>
          </>
        }
      >
        <form
          onSubmit={(event) => {
            event.preventDefault();
            saveView();
          }}
        >
          <Input
            ref={nameRef}
            label={strings.table.viewName}
            value={viewName}
            onChange={(event) => setViewName(event.target.value)}
            error={viewNameError}
            maxLength={40}
          />
        </form>
      </Dialog>
    </div>
  );
}

/** The laid-out width of the table's frame, measured before paint so the
 *  layout does not flash from table to cards; 0 where there is no layout. */
function useFrameWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const frame = ref.current;
    if (!frame) {
      return undefined;
    }
    setWidth(frame.clientWidth);
    if (typeof ResizeObserver === 'undefined') {
      return undefined;
    }
    const observer = new ResizeObserver((entries) => setWidth(Math.round(entries[0]?.contentRect.width ?? 0)));
    observer.observe(frame);
    return () => observer.disconnect();
  }, []);
  return { ref, width };
}

interface TableCardProps<Row> {
  readonly row: Row;
  readonly columns: readonly DataTableColumn<Row>[];
  readonly onRowClick?: (row: Row) => void;
  readonly onKeyDown: (event: KeyboardEvent<HTMLElement>) => void;
}

/** One row as a card: title and state on the first line, the row menu at
 *  the top right, every other non-empty field as a labelled line. */
function TableCard<Row>({ row, columns, onRowClick, onKeyDown }: TableCardProps<Row>) {
  const primary: ReactNode[] = [];
  const state: ReactNode[] = [];
  const action: ReactNode[] = [];
  const details: { id: string; label: ReactNode; value: ReactNode; numeric?: boolean }[] = [];
  columns.forEach((item, index) => {
    const slot = cardSlot(item, index, columns);
    if (slot === 'hidden') {
      return;
    }
    const value = item.cell(row);
    if (slot === 'primary') {
      primary.push(<div key={item.id}>{value}</div>);
    } else if (slot === 'state') {
      state.push(<div key={item.id}>{value}</div>);
    } else if (slot === 'action') {
      action.push(<div key={item.id}>{value}</div>);
    } else if (!isEmptyCell(value)) {
      details.push({ id: item.id, label: item.cardLabel ?? item.header, value, numeric: item.numeric });
    }
  });
  return (
    <li
      className={onRowClick ? 'co-card-row co-card-row--clickable' : 'co-card-row'}
      tabIndex={onRowClick ? 0 : undefined}
      onClick={onRowClick ? () => onRowClick(row) : undefined}
      onKeyDown={onRowClick ? onKeyDown : undefined}
    >
      <div className="co-card-row__head">
        <div className="co-card-row__primary">{primary}</div>
        {state.length > 0 && <div className="co-card-row__state">{state}</div>}
        {action.length > 0 && <div className="co-card-row__action">{action}</div>}
      </div>
      {details.length > 0 && (
        <dl className="co-card-row__details">
          {details.map((detail) => (
            <div key={detail.id} className="co-card-row__detail">
              <dt className="co-card-row__label">{detail.label}</dt>
              <dd className={detail.numeric ? 'co-card-row__value tabular' : 'co-card-row__value'}>{detail.value}</dd>
            </div>
          ))}
        </dl>
      )}
    </li>
  );
}
