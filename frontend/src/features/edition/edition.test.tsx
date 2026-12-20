import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

import { APP_VERSION, strings } from '../../strings';
import { ALL_NOTICES, CE_EDITION, LICENSE_TEXT, NOTICE_TEXT, PLUGIN_EDITION, pageLoader } from '../../test/extensionPlugin';
import { makeStatus } from '../../test/fixtures';
import { ADMIN, TECHNICIAN, holdFetch, renderApp, stubFetch, warmUpApp, type FetchAnswer } from '../../test/render';

beforeAll(warmUpApp);

afterEach(() => {
  vi.unstubAllGlobals();
});

function routes(me: typeof ADMIN | typeof TECHNICIAN, extra: Record<string, FetchAnswer> = {}) {
  return {
    'GET /api/v1/auth/me': { status: 200, body: me },
    'GET /api/v1/system/status': { status: 200, body: makeStatus() },
    'GET /api/v1/edition': { status: 200, body: CE_EDITION },
    ...extra,
  };
}

const FAILURE = { status: 500, body: { title: 'Internal Server Error', status: 500, detail: 'The server could not read the edition.', request_id: 'req-edition-1' } };

describe('/settings/edition', () => {
  it('shows the Community Edition, level 1, one line about other editions and the designed "No plugins" state', async () => {
    stubFetch(routes(ADMIN));
    renderApp('/settings/edition', undefined, undefined, pageLoader().loadModule);
    expect(await screen.findByRole('heading', { level: 1, name: strings.editionPage.title })).toBeTruthy();
    const card = await screen.findByTestId('edition-card');
    expect(within(card).getByRole('heading', { level: 2, name: strings.editionPage.community })).toBeTruthy();
    expect(within(card).getByTestId('edition-level').textContent).toBe('1');
    expect(card.textContent).toContain(APP_VERSION);
    expect(card.textContent).toContain(strings.licence);
    // One plain line about other editions, nothing more.
    expect(screen.getAllByText(/other editions/i)).toHaveLength(1);
    expect(screen.getByTestId('edition-ee-line').textContent).toBe(strings.editionPage.otherEditions);
    const plugins = screen.getByTestId('plugins-card');
    // No call to action anywhere on the page body: no nag, no upsell.
    expect(within(card).queryByRole('button')).toBeNull();
    expect(within(plugins).queryByRole('button')).toBeNull();
    expect(within(card).queryByRole('link')).toBeNull();
    expect(within(plugins).getByRole('heading', { level: 3, name: strings.editionPage.noPlugins })).toBeTruthy();
    expect(within(plugins).queryByRole('list')).toBeNull();
    const subnav = screen.getByRole('navigation', { name: strings.settingsNav.label });
    expect(within(subnav).getByRole('link', { name: strings.settingsNav.edition }).getAttribute('aria-current')).toBe('page');
  });

  it('lists the plugins with name, version, level and status, and why one was refused', async () => {
    stubFetch(routes(ADMIN, { 'GET /api/v1/edition': { status: 200, body: PLUGIN_EDITION } }));
    renderApp('/settings/edition', undefined, undefined, pageLoader().loadModule);
    const list = await screen.findByRole('list', { name: strings.editionPage.tableCaption });
    const rows = within(list).getAllByTestId('plugin-row');
    expect(rows).toHaveLength(2);
    const [loaded, refused] = rows as [HTMLElement, HTMLElement];
    expect(loaded.textContent).toContain('shift-notes');
    expect(loaded.textContent).toContain('checkorca-shift-notes');
    expect(loaded.textContent).toContain('1.2.0');
    expect(within(loaded).getByTestId('plugin-status').textContent).toBe(strings.editionPage.status.loaded);
    expect(loaded.textContent).toContain('Shift notes');
    expect(loaded.textContent).toContain('Escalation matrix');
    expect(loaded.textContent).not.toContain(strings.editionPage.refusedBecause);
    expect(refused.textContent).toContain('ticket-bridge');
    expect(refused.textContent).toContain('0.9.0');
    expect(within(refused).getByTestId('plugin-status').textContent).toBe(strings.editionPage.status.refused);
    expect(within(refused).getByText(strings.editionPage.refusedBecause)).toBeTruthy();
    expect(refused.textContent).toContain('it was built for extension API level 2; this is level 1');
    // A refused plugin's pages are never offered.
    expect(refused.textContent).not.toContain('Ticket queue');
    expect(screen.getByText('1 loaded, 1 refused')).toBeTruthy();
    expect(within(screen.getByTestId('edition-card')).getByText('2')).toBeTruthy();
  });

  it('shows a skeleton while the edition loads', async () => {
    stubFetch(routes(ADMIN));
    const release = holdFetch('/api/v1/edition');
    renderApp('/settings/edition');
    expect(await screen.findByRole('heading', { level: 1, name: strings.editionPage.title })).toBeTruthy();
    expect((await screen.findByRole('status', { busy: true })).textContent).toContain(strings.states.loading);
    release();
    expect(await screen.findByTestId('edition-card')).toBeTruthy();
  });

  it('shows the error with its request id and a retry', async () => {
    const user = userEvent.setup();
    let attempt = 0;
    stubFetch(
      routes(ADMIN, {
        'GET /api/v1/edition': () => {
          attempt += 1;
          return attempt === 1 ? FAILURE : { status: 200, body: CE_EDITION };
        },
      }),
    );
    renderApp('/settings/edition');
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('req-edition-1');
    await user.click(within(alert).getByRole('button', { name: strings.states.retry }));
    expect(await screen.findByTestId('edition-card')).toBeTruthy();
  });
});

describe('/settings/licences', () => {
  it('shows LICENSE, NOTICE and THIRD_PARTY_NOTICES as text, each in its own panel, with in-page links', async () => {
    const user = userEvent.setup();
    stubFetch(routes(ADMIN, { 'GET /api/v1/edition/licences': { status: 200, body: ALL_NOTICES } }));
    renderApp('/settings/licences');
    expect(await screen.findByRole('heading', { level: 1, name: strings.licences.title })).toBeTruthy();
    const notices = await screen.findAllByTestId('licence-notice');
    expect(notices.map((notice) => within(notice).getByRole('heading', { level: 2 }).textContent)).toEqual(['LICENSE', 'NOTICE', 'THIRD_PARTY_NOTICES']);
    const license = screen.getByRole('region', { name: 'Text of LICENSE' });
    expect(license.tagName).toBe('DIV');
    expect(license.getAttribute('tabindex')).toBe('0');
    expect(within(license).getByText((_, element) => element?.tagName === 'PRE' && element.textContent === LICENSE_TEXT)).toBeTruthy();
    expect(screen.getByRole('region', { name: 'Text of NOTICE' }).textContent).toBe(NOTICE_TEXT);
    expect(screen.getAllByText('240 lines', { exact: false })).toHaveLength(2);

    const contents = screen.getByRole('navigation', { name: strings.licences.contents });
    const links = within(contents).getAllByRole('link');
    expect(links.map((link) => link.getAttribute('href'))).toEqual(['#licence-license', '#licence-notice', '#licence-third-party-notices']);
    await user.click(links[2] as HTMLElement);
    expect(document.activeElement?.textContent).toBe('THIRD_PARTY_NOTICES');
    await user.click(within(notices[2] as HTMLElement).getByRole('link', { name: strings.licences.toTop }));
    expect(document.activeElement?.textContent).toBe(strings.licences.contents);
  });

  it('leaves out a missing file', async () => {
    stubFetch(routes(ADMIN, { 'GET /api/v1/edition/licences': { status: 200, body: ALL_NOTICES.slice(0, 2) } }));
    renderApp('/settings/licences');
    const notices = await screen.findAllByTestId('licence-notice');
    expect(notices).toHaveLength(2);
    expect(screen.queryByText('THIRD_PARTY_NOTICES')).toBeNull();
    expect(within(screen.getByRole('navigation', { name: strings.licences.contents })).getAllByRole('link')).toHaveLength(2);
  });

  it('shows a single file without the in-page links', async () => {
    stubFetch(routes(ADMIN, { 'GET /api/v1/edition/licences': { status: 200, body: ALL_NOTICES.slice(0, 1) } }));
    renderApp('/settings/licences');
    expect(await screen.findAllByTestId('licence-notice')).toHaveLength(1);
    expect(screen.queryByRole('navigation', { name: strings.licences.contents })).toBeNull();
    expect(screen.queryByRole('link', { name: strings.licences.toTop })).toBeNull();
  });

  it('shows a designed empty state when no file was found', async () => {
    stubFetch(routes(ADMIN, { 'GET /api/v1/edition/licences': { status: 200, body: [] } }));
    renderApp('/settings/licences');
    expect(await screen.findByRole('heading', { level: 3, name: strings.licences.emptyTitle })).toBeTruthy();
  });

  it('shows a skeleton while loading, then the error with its request id and a retry', async () => {
    const user = userEvent.setup();
    let attempt = 0;
    stubFetch(
      routes(ADMIN, {
        'GET /api/v1/edition/licences': () => {
          attempt += 1;
          return attempt === 1 ? { status: 500, body: { title: 'Internal Server Error', status: 500, request_id: 'req-licences-1' } } : { status: 200, body: ALL_NOTICES };
        },
      }),
    );
    const release = holdFetch('/edition/licences');
    renderApp('/settings/licences');
    expect((await screen.findByRole('status', { busy: true })).textContent).toContain(strings.states.loading);
    release();
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('req-licences-1');
    await user.click(within(alert).getByRole('button', { name: strings.states.retry }));
    expect(await screen.findAllByTestId('licence-notice')).toHaveLength(3);
  });
});

describe('technician access', () => {
  it('opens Edition and Licences for a technician, with only those two in Settings', async () => {
    stubFetch(routes(TECHNICIAN, { 'GET /api/v1/edition/licences': { status: 200, body: ALL_NOTICES } }));
    const { router } = renderApp('/settings/edition');
    expect(await screen.findByTestId('edition-card')).toBeTruthy();
    const subnav = screen.getByRole('navigation', { name: strings.settingsNav.label });
    expect(within(subnav).getAllByRole('link').map((link) => link.textContent)).toEqual([strings.settingsNav.edition, strings.settingsNav.licences]);
    const sidebar = screen.getAllByRole('navigation', { name: strings.nav.primary })[0] as HTMLElement;
    const settings = within(sidebar).getByRole('link', { name: strings.nav.settings });
    expect(settings.getAttribute('href')).toBe('/settings/edition');
    expect(settings.getAttribute('aria-current')).toBe('page');
    await router.navigate({ to: '/settings/licences' });
    expect(await screen.findAllByTestId('licence-notice')).toHaveLength(3);
    expect(within(sidebar).getByRole('link', { name: strings.nav.settings }).getAttribute('aria-current')).toBe('page');
  });
});
