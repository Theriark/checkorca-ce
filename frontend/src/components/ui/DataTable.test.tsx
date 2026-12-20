import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ApiError } from '../../api/client';
import { strings } from '../../strings';
import { DataTable } from './DataTable';
import { CARD_LAYOUT_QUERY, cardSlot, readSavedViews, sortRows, type DataTableColumn } from './dataTableUtils';

interface Row {
  readonly id: string;
  readonly name: string;
  readonly runs: number | null;
}

const COLUMNS: readonly DataTableColumn<Row>[] = [
  { id: 'name', header: 'Name', cell: (row) => row.name, sortValue: (row) => row.name },
  { id: 'runs', header: 'Runs', cell: (row) => row.runs ?? '–', sortValue: (row) => row.runs, align: 'end', numeric: true },
];

const ROWS: readonly Row[] = [
  { id: 'b', name: 'Bravo', runs: 2 },
  { id: 'a', name: 'alpha', runs: 10 },
  { id: 'c', name: 'Charlie', runs: null },
];

function bodyNames(): string[] {
  const body = document.querySelector('tbody');
  return body ? Array.from(body.querySelectorAll('tr')).map((row) => row.querySelector('td')?.textContent ?? '') : [];
}

describe('sortRows', () => {
  it('sorts strings case-insensitively, numbers numerically, nulls last', () => {
    expect(sortRows(ROWS, COLUMNS[0], 'asc').map((row) => row.id)).toEqual(['a', 'b', 'c']);
    expect(sortRows(ROWS, COLUMNS[1], 'asc').map((row) => row.id)).toEqual(['b', 'a', 'c']);
    expect(sortRows(ROWS, COLUMNS[1], 'desc').map((row) => row.id)).toEqual(['c', 'a', 'b']);
    expect(sortRows(ROWS, undefined, 'asc')).toBe(ROWS);
  });
});

describe('DataTable', () => {
  it('renders rows with a sticky header and sorts by clicking a column', async () => {
    const user = userEvent.setup();
    render(<DataTable tableId="t1" caption="Jobs" columns={COLUMNS} rows={ROWS} getRowId={(row) => row.id} />);
    expect(screen.getByRole('table', { name: 'Jobs' })).toBeTruthy();
    expect(document.querySelector('thead')?.className).toContain('co-table__head');
    expect(bodyNames()).toEqual(['Bravo', 'alpha', 'Charlie']);

    const header = screen.getByRole('columnheader', { name: /Name/ });
    await user.click(within(header).getByRole('button'));
    expect(header.getAttribute('aria-sort')).toBe('ascending');
    expect(bodyNames()).toEqual(['alpha', 'Bravo', 'Charlie']);

    await user.click(within(header).getByRole('button'));
    expect(header.getAttribute('aria-sort')).toBe('descending');
    expect(bodyNames()).toEqual(['Charlie', 'Bravo', 'alpha']);
  });

  it('switches density', async () => {
    const user = userEvent.setup();
    render(<DataTable tableId="t2" caption="Jobs" columns={COLUMNS} rows={ROWS} getRowId={(row) => row.id} />);
    const group = screen.getByRole('group', { name: strings.table.density });
    const compact = within(group).getByRole('button', { name: strings.table.compact });
    expect(compact.getAttribute('aria-pressed')).toBe('false');
    await user.click(compact);
    expect(compact.getAttribute('aria-pressed')).toBe('true');
    expect(document.querySelector('.co-table-wrap')?.className).toContain('co-table-wrap--compact');
  });

  it('saves the current sort and density as a named view in localStorage', async () => {
    const user = userEvent.setup();
    render(<DataTable tableId="t3" caption="Jobs" columns={COLUMNS} rows={ROWS} getRowId={(row) => row.id} />);
    await user.click(within(screen.getByRole('columnheader', { name: /Runs/ })).getByRole('button'));
    await user.click(screen.getByRole('button', { name: strings.table.saveView }));
    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByLabelText(strings.table.viewName), 'Most runs');
    await user.click(within(dialog).getByRole('button', { name: strings.common.save }));
    const views = readSavedViews('t3');
    expect(views).toHaveLength(1);
    expect(views[0]).toMatchObject({ name: 'Most runs', sortColumn: 'runs', sortDirection: 'asc', density: 'comfortable' });
    expect(screen.getByRole('combobox', { name: strings.table.views }).textContent).toContain('Most runs');
  });

  it('applies a saved view after a remount and deletes it', async () => {
    const user = userEvent.setup();
    window.localStorage.setItem(
      'checkorca.table.t6.views',
      JSON.stringify([{ id: 'v1', name: 'Fewest runs', sortColumn: 'runs', sortDirection: 'desc', density: 'compact' }]),
    );
    render(<DataTable tableId="t6" caption="Jobs" columns={COLUMNS} rows={ROWS} getRowId={(row) => row.id} />);
    const views = screen.getByRole('combobox', { name: strings.table.views });
    expect(views.textContent).toContain(strings.table.defaultView);
    await user.click(views);
    await user.click(await screen.findByRole('option', { name: 'Fewest runs' }));
    expect(screen.getByRole('columnheader', { name: /Runs/ }).getAttribute('aria-sort')).toBe('descending');
    expect(bodyNames()).toEqual(['Charlie', 'alpha', 'Bravo']);
    expect(document.querySelector('.co-table-wrap')?.className).toContain('co-table-wrap--compact');
    await user.click(screen.getByRole('button', { name: strings.table.deleteView }));
    expect(readSavedViews('t6')).toEqual([]);
    expect(screen.getByRole('columnheader', { name: /Runs/ }).getAttribute('aria-sort')).toBeNull();
  });

  it('ignores malformed entries in localStorage', () => {
    window.localStorage.setItem(
      'checkorca.table.t7.views',
      JSON.stringify([
        { id: 'ok', name: 'Fine', sortColumn: null, sortDirection: 'asc', density: 'comfortable' },
        { id: 'bad-direction', name: 'x', sortColumn: 'a', sortDirection: 'sideways', density: 'compact' },
        { name: 'no id', sortColumn: null, sortDirection: 'asc', density: 'compact' },
        'a string',
        null,
      ]),
    );
    expect(readSavedViews('t7').map((view) => view.id)).toEqual(['ok']);
    window.localStorage.setItem('checkorca.table.t8.views', '{not json');
    expect(readSavedViews('t8')).toEqual([]);
  });

  it('opens a clickable row with the keyboard as well as the mouse', async () => {
    const user = userEvent.setup();
    const onRowClick = vi.fn();
    render(<DataTable tableId="t9" caption="Jobs" columns={COLUMNS} rows={ROWS} getRowId={(row) => row.id} onRowClick={onRowClick} />);
    const rows = document.querySelectorAll('tbody tr');
    expect(rows[0]?.getAttribute('tabindex')).toBe('0');
    (rows[0] as HTMLElement).focus();
    await user.keyboard('{Enter}');
    expect(onRowClick).toHaveBeenLastCalledWith(ROWS[0]);
    (rows[1] as HTMLElement).focus();
    await user.keyboard(' ');
    expect(onRowClick).toHaveBeenLastCalledWith(ROWS[1]);
    await user.click(rows[2] as HTMLElement);
    expect(onRowClick).toHaveBeenLastCalledWith(ROWS[2]);
    expect(onRowClick).toHaveBeenCalledTimes(3);
  });

  it('refuses an empty view name', async () => {
    const user = userEvent.setup();
    render(<DataTable tableId="t4" caption="Jobs" columns={COLUMNS} rows={ROWS} getRowId={(row) => row.id} />);
    await user.click(screen.getByRole('button', { name: strings.table.saveView }));
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: strings.common.save }));
    expect(within(dialog).getByRole('alert')).toBeTruthy();
    expect(readSavedViews('t4')).toEqual([]);
  });

  it('shows the loading, empty and error states', async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    const { rerender } = render(
      <DataTable tableId="t5" caption="Jobs" columns={COLUMNS} rows={[]} getRowId={(row) => row.id} loading skeletonRows={2} />,
    );
    expect(screen.getByRole('status').textContent).toContain(strings.states.loading);
    expect(document.querySelectorAll('.co-skeleton').length).toBeGreaterThan(0);

    rerender(
      <DataTable tableId="t5" caption="Jobs" columns={COLUMNS} rows={[]} getRowId={(row) => row.id} emptyTitle="No jobs yet" />,
    );
    expect(screen.getByRole('heading', { name: 'No jobs yet' })).toBeTruthy();

    rerender(
      <DataTable
        tableId="t5"
        caption="Jobs"
        columns={COLUMNS}
        rows={[]}
        getRowId={(row) => row.id}
        error={new ApiError({ title: 'Bad Gateway', status: 502, request_id: 'req-5' })}
        onRetry={onRetry}
      />,
    );
    expect(screen.getByRole('alert').textContent).toContain('req-5');
    await user.click(screen.getByRole('button', { name: strings.states.retry }));
    expect(onRetry).toHaveBeenCalledTimes(1);

    // While the retry runs, its button says so.
    rerender(
      <DataTable
        tableId="t5"
        caption="Jobs"
        columns={COLUMNS}
        rows={[]}
        getRowId={(row) => row.id}
        error={new ApiError({ title: 'Bad Gateway', status: 502, request_id: 'req-5' })}
        onRetry={onRetry}
        retrying
      />,
    );
    expect(within(screen.getByRole('alert')).getByRole('button').getAttribute('aria-busy')).toBe('true');
  });
});

describe('DataTable on a phone (card layout)', () => {
  interface Job {
    readonly id: string;
    readonly name: string;
    readonly state: string;
    readonly notes: string | null;
    readonly created: string;
  }
  const JOBS: readonly Job[] = [
    { id: 'j1', name: 'Nightly file backup', state: 'Missed', notes: null, created: '3 Dec 2026' },
    { id: 'j2', name: 'Archive copy', state: 'Verified', notes: 'Copied to the second site', created: '1 Dec 2026' },
  ];
  const JOB_COLUMNS: readonly DataTableColumn<Job>[] = [
    { id: 'name', header: 'Job', cell: (row) => row.name, sortValue: (row) => row.name },
    { id: 'notes', header: 'Notes', cell: (row) => row.notes },
    { id: 'state', header: 'State', card: 'state', cell: (row) => <span data-testid="state">{row.state}</span>, sortValue: (row) => row.state },
    { id: 'created', header: 'Created', cell: (row) => row.created, numeric: true },
    { id: 'actions', header: <span className="sr-only">Actions</span>, cell: (row) => <button type="button">Actions for {row.name}</button> },
  ];

  let restore: () => void = () => undefined;
  beforeEach(() => {
    const original = window.matchMedia;
    window.matchMedia = (query: string): MediaQueryList => ({
      matches: query === CARD_LAYOUT_QUERY,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(() => false),
    });
    restore = () => {
      window.matchMedia = original;
    };
  });
  afterEach(() => restore());

  it('renders one card per row: the name and the state on the first line, labelled fields under it, no table', () => {
    render(<DataTable tableId="cards1" caption="Jobs" columns={JOB_COLUMNS} rows={JOBS} getRowId={(row) => row.id} />);
    expect(screen.queryByRole('table')).toBeNull();
    const list = screen.getByRole('list', { name: 'Jobs' });
    const cards = within(list).getAllByRole('listitem');
    expect(cards).toHaveLength(2);
    const first = cards[0] as HTMLElement;
    const head = first.querySelector('.co-card-row__head') as HTMLElement;
    // The state sits beside the name, never in a column off to the side.
    expect(within(head).getByText('Nightly file backup')).toBeTruthy();
    expect(within(head).getByTestId('state').textContent).toBe('Missed');
    expect(within(head).getByRole('button', { name: 'Actions for Nightly file backup' })).toBeTruthy();
    // Secondary fields are labelled lines; an empty one is left out.
    const labels = Array.from(first.querySelectorAll('dt')).map((item) => item.textContent);
    expect(labels).toEqual(['Created']);
    expect(Array.from((cards[1] as HTMLElement).querySelectorAll('dt')).map((item) => item.textContent)).toEqual(['Notes', 'Created']);
    // Density is a table control; cards have one density.
    expect(screen.queryByRole('group', { name: strings.table.density })).toBeNull();
  });

  it('opens a card with the keyboard and sorts the cards with a select', async () => {
    const user = userEvent.setup();
    const onRowClick = vi.fn();
    render(<DataTable tableId="cards2" caption="Jobs" columns={JOB_COLUMNS} rows={JOBS} getRowId={(row) => row.id} onRowClick={onRowClick} />);
    const cards = screen.getAllByRole('listitem');
    (cards[1] as HTMLElement).focus();
    await user.keyboard('{Enter}');
    expect(onRowClick).toHaveBeenCalledWith(JOBS[1]);

    await user.click(screen.getByRole('combobox', { name: strings.table.sortBy }));
    await user.click(await screen.findByRole('option', { name: 'Job, ascending' }));
    const names = () => screen.getAllByRole('listitem').map((card) => card.querySelector('.co-card-row__primary')?.textContent);
    expect(names()).toEqual(['Archive copy', 'Nightly file backup']);
    await user.click(screen.getByRole('combobox', { name: strings.table.sortBy }));
    await user.click(await screen.findByRole('option', { name: 'Job, descending' }));
    expect(names()).toEqual(['Nightly file backup', 'Archive copy']);
  });

  it('shows skeleton cards while loading and keeps the empty state', () => {
    const { rerender } = render(<DataTable tableId="cards3" caption="Jobs" columns={JOB_COLUMNS} rows={[]} getRowId={(row) => row.id} loading />);
    expect(screen.getByRole('status').textContent).toContain(strings.states.loading);
    expect(document.querySelectorAll('.co-card-row .co-skeleton').length).toBeGreaterThan(0);
    rerender(<DataTable tableId="cards3" caption="Jobs" columns={JOB_COLUMNS} rows={[]} getRowId={(row) => row.id} emptyTitle="No jobs yet" />);
    expect(screen.getByRole('heading', { name: 'No jobs yet' })).toBeTruthy();
  });

  it('keeps the table above the phone width', () => {
    restore();
    render(<DataTable tableId="cards4" caption="Jobs" columns={JOB_COLUMNS} rows={JOBS} getRowId={(row) => row.id} />);
    expect(screen.getByRole('table', { name: 'Jobs' })).toBeTruthy();
    expect(screen.queryByRole('list', { name: 'Jobs' })).toBeNull();
  });
});

describe('DataTable in a frame narrower than its minimum width', () => {
  it('switches to cards instead of cutting columns, and stays a table when it fits', () => {
    const descriptor = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'clientWidth');
    let frame = 630;
    Object.defineProperty(HTMLElement.prototype, 'clientWidth', {
      configurable: true,
      get(this: HTMLElement) {
        return this.classList.contains('co-table-wrap') ? frame : 0;
      },
    });
    try {
      const { unmount } = render(<DataTable tableId="fit1" caption="Jobs" columns={COLUMNS} rows={ROWS} getRowId={(row) => row.id} minWidth={720} />);
      expect(screen.queryByRole('table')).toBeNull();
      expect(screen.getAllByRole('listitem')).toHaveLength(3);
      unmount();
      frame = 900;
      render(<DataTable tableId="fit2" caption="Jobs" columns={COLUMNS} rows={ROWS} getRowId={(row) => row.id} minWidth={720} />);
      expect(screen.getByRole('table', { name: 'Jobs' })).toBeTruthy();
    } finally {
      if (descriptor) {
        Object.defineProperty(HTMLElement.prototype, 'clientWidth', descriptor);
      }
    }
  });
});

describe('cardSlot', () => {
  it('makes the first column the title, an actions column the menu and the rest details', () => {
    const columns: readonly DataTableColumn<Row>[] = [
      { id: 'name', header: 'Name', cell: (row) => row.name },
      { id: 'runs', header: 'Runs', cell: (row) => row.runs },
      { id: 'actions', header: 'Actions', cell: () => null },
    ];
    expect(columns.map((column, index) => cardSlot(column, index, columns))).toEqual(['primary', 'detail', 'action']);
    const claimed = [columns[0] as DataTableColumn<Row>, { ...(columns[1] as DataTableColumn<Row>), card: 'primary' as const }];
    expect(claimed.map((column, index) => cardSlot(column, index, claimed))).toEqual(['detail', 'primary']);
  });
});
