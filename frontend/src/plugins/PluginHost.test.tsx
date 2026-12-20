import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Puzzle } from 'lucide-react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

import { PRODUCT_NAME, strings } from '../strings';
import { CE_EDITION, ESCALATION_SCRIPT, PLUGIN_EDITION, SHIFT_NOTES_SCRIPT, pageLoader } from '../test/extensionPlugin';
import { makeStatus } from '../test/fixtures';
import { ADMIN, TECHNICIAN, renderApp, stubFetch, warmUpApp } from '../test/render';
import { PluginHost } from './PluginHost';
import { canSee, isExtensionPath, loadedExtensions } from './extensions';
import { collectPlugins, plugins, type FrontendPlugin } from './index';
import { collectSlots, usePluginSlot, type PluginSlots } from './slots';

function Probe({ slot }: { readonly slot: keyof PluginSlots }) {
  const items = usePluginSlot(slot);
  return <output data-testid={slot}>{items.length}</output>;
}

const FAKE: FrontendPlugin = {
  name: 'fake',
  routes: [{ path: '/reports', component: () => <p>Reports</p> }],
  menu: [{ to: '/reports', label: 'Reports', icon: Puzzle }],
  dashboardWidgets: [{ id: 'w', title: 'Widget', component: () => <p>w</p> }],
  clientTabs: [{ id: 'tab', label: 'Tab', component: () => <p>tab</p> }],
  settingsPages: [{ id: 'page', label: 'Page', component: () => <p>page</p> }],
};

function renderHost(hostPlugins?: readonly FrontendPlugin[]) {
  const SLOTS: readonly (keyof PluginSlots)[] = ['routes', 'menu', 'dashboardWidgets', 'clientTabs', 'settingsPages'];
  render(
    <QueryClientProvider client={new QueryClient()}>
      <PluginHost plugins={hostPlugins}>
        {SLOTS.map((slot) => (
          <Probe key={slot} slot={slot} />
        ))}
      </PluginHost>
    </QueryClientProvider>,
  );
  return SLOTS;
}

function editionRoutes(me: typeof ADMIN | typeof TECHNICIAN, edition: unknown = PLUGIN_EDITION) {
  return {
    'GET /api/v1/auth/me': { status: 200, body: me },
    'GET /api/v1/system/status': { status: 200, body: makeStatus() },
    'GET /api/v1/edition': { status: 200, body: edition },
    'GET /api/v1/settings': { status: 200, body: {} },
    'GET /api/v1/clients': { status: 200, body: { items: [], next_cursor: null } },
  };
}

async function sidebar(): Promise<HTMLElement> {
  return (await screen.findAllByRole('navigation', { name: strings.nav.primary }))[0] as HTMLElement;
}

describe('plugin slot', () => {
  it('finds no plugin in the Community Edition', () => {
    expect(plugins).toEqual([]);
  });

  it('collects the default export of every module, ordered by path', () => {
    const found = collectPlugins({
      './zeta/index.ts': { default: { name: 'zeta' } },
      './alpha/index.ts': { default: { name: 'alpha' } },
    });
    expect(found.map((plugin) => plugin.name)).toEqual(['alpha', 'zeta']);
  });
});

describe('server UI extensions', () => {
  it('keeps the pages of loaded plugins only, with the plugin name', () => {
    const pages = loadedExtensions(PLUGIN_EDITION.plugins);
    expect(pages.map((page) => [page.id, page.plugin])).toEqual([
      ['shift-notes', 'shift-notes'],
      ['escalation-matrix', 'shift-notes'],
    ]);
    expect(loadedExtensions(CE_EDITION.plugins)).toEqual([]);
  });

  it('shows an admin page to admins only and a technician page to both', () => {
    const [main, settings] = loadedExtensions(PLUGIN_EDITION.plugins);
    expect(main && canSee(main, 'technician')).toBe(true);
    expect(main && canSee(main, 'admin')).toBe(true);
    expect(settings && canSee(settings, 'technician')).toBe(false);
    expect(settings && canSee(settings, 'admin')).toBe(true);
    expect(main && canSee(main, null)).toBe(false);
  });

  it('matches /ext/<id> and nothing deeper', () => {
    expect(isExtensionPath('/ext/shift-notes')).toBe(true);
    expect(isExtensionPath('/ext/')).toBe(false);
    expect(isExtensionPath('/ext/a/b')).toBe(false);
  });
});

describe('PluginHost', () => {
  it('gives every slot empty in the Community Edition', () => {
    const slots = renderHost();
    for (const slot of slots) {
      expect(screen.getByTestId(slot).textContent).toBe('0');
    }
  });

  it('merges the contributions of a plugin into each slot', () => {
    renderHost([FAKE, { name: 'second', menu: [{ to: '/x', label: 'X', icon: Puzzle }] }]);
    expect(screen.getByTestId('routes').textContent).toBe('1');
    expect(screen.getByTestId('menu').textContent).toBe('2');
    expect(screen.getByTestId('dashboardWidgets').textContent).toBe('1');
    expect(screen.getByTestId('clientTabs').textContent).toBe('1');
    expect(screen.getByTestId('settingsPages').textContent).toBe('1');
    expect(collectSlots([FAKE]).menu[0]?.label).toBe('Reports');
  });
});

describe('PluginHost with a server plugin', () => {
  beforeAll(warmUpApp);

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('adds the main page of a loaded plugin to the sidebar and mounts its script on /ext/<id>', async () => {
    const user = userEvent.setup();
    stubFetch(editionRoutes(ADMIN));
    const loader = pageLoader();
    const { history } = renderApp('/clients', undefined, undefined, loader.loadModule);
    const link = await within(await sidebar()).findByRole('link', { name: 'Shift notes' });
    expect(link.getAttribute('href')).toBe('/ext/shift-notes');
    await user.click(link);
    expect(await screen.findByRole('heading', { level: 1, name: 'Shift notes' })).toBeTruthy();
    expect(await screen.findByText(`Page page.js for ${ADMIN.email}`)).toBeTruthy();
    expect(history.location.pathname).toBe('/ext/shift-notes');
    expect(loader.mounted[0]?.script).toBe(SHIFT_NOTES_SCRIPT);
    expect(loader.mounted[0]?.context).toEqual({ user: { email: ADMIN.email, role: 'admin' }, theme: 'light', apiBase: '/api/v1/ext/shift-notes/' });
    expect(within(await sidebar()).getByRole('link', { name: 'Shift notes' }).getAttribute('aria-current')).toBe('page');
    // Leaving the page runs the cleanup mount returned.
    await user.click(within(await sidebar()).getByRole('link', { name: strings.nav.clients }));
    await waitFor(() => expect(loader.cleaned).toEqual([SHIFT_NOTES_SCRIPT]));
  });

  it('skips a refused plugin: no entry, and its page address is not found', async () => {
    stubFetch(editionRoutes(ADMIN));
    const loader = pageLoader();
    renderApp('/clients', undefined, undefined, loader.loadModule);
    await within(await sidebar()).findByRole('link', { name: 'Shift notes' });
    expect(within(await sidebar()).queryByRole('link', { name: 'Ticket queue' })).toBeNull();
    expect(screen.queryByText('Ticket queue')).toBeNull();
  });

  it('answers 404 on the page of a refused plugin without loading its script', async () => {
    stubFetch(editionRoutes(ADMIN));
    const loader = pageLoader();
    renderApp('/ext/ticket-queue', undefined, undefined, loader.loadModule);
    expect(await screen.findByRole('heading', { level: 1, name: strings.notFound.title })).toBeTruthy();
    expect(loader.loaded).toEqual([]);
  });

  it('puts a settings page in the Settings sub-navigation, not the sidebar, for an admin', async () => {
    stubFetch(editionRoutes(ADMIN));
    const loader = pageLoader();
    renderApp('/ext/escalation-matrix', undefined, undefined, loader.loadModule);
    expect(await screen.findByRole('heading', { level: 1, name: 'Escalation matrix' })).toBeTruthy();
    const subnav = screen.getByRole('navigation', { name: strings.settingsNav.label });
    expect(within(subnav).getByRole('link', { name: 'Escalation matrix' }).getAttribute('aria-current')).toBe('page');
    expect(within(await sidebar()).queryByRole('link', { name: 'Escalation matrix' })).toBeNull();
    expect(within(await sidebar()).getByRole('link', { name: strings.nav.settings }).getAttribute('aria-current')).toBeNull();
    expect(await screen.findByText(`Page escalation.js for ${ADMIN.email}`)).toBeTruthy();
    expect(loader.loaded).toEqual([ESCALATION_SCRIPT]);
  });

  it('respects min_role: a technician sees the reader page but not the admin one, by menu or by address', async () => {
    stubFetch(editionRoutes(TECHNICIAN));
    const loader = pageLoader();
    renderApp('/settings/edition', undefined, undefined, loader.loadModule);
    const subnav = await screen.findByRole('navigation', { name: strings.settingsNav.label });
    await within(await sidebar()).findByRole('link', { name: 'Shift notes' });
    expect(within(subnav).queryByRole('link', { name: 'Escalation matrix' })).toBeNull();
    expect(within(subnav).getAllByRole('link').map((link) => link.textContent)).toEqual([strings.settingsNav.edition, strings.settingsNav.licences]);
    vi.unstubAllGlobals();

    stubFetch(editionRoutes(TECHNICIAN));
    renderApp('/ext/escalation-matrix', undefined, undefined, loader.loadModule);
    expect(await screen.findByText(strings.notFound.adminOnly)).toBeTruthy();
    expect(loader.loaded).toEqual([]);
  });

  it.each([
    ['an admin page', '/ext/escalation-matrix', strings.notFound.adminOnly],
    ['an unknown page', '/ext/no-such-ext', strings.notFound.unknownExtension],
  ])('shows %s to a technician as the in-shell 404: no second main, toolbar, logo or theme toggle', async (_, path, reason) => {
    stubFetch(editionRoutes(TECHNICIAN));
    renderApp(path, undefined, undefined, pageLoader().loadModule);
    expect(await screen.findByText(reason)).toBeTruthy();
    const notFound = screen.getByTestId('not-found');
    expect(within(notFound).getByRole('heading', { level: 1, name: strings.notFound.title })).toBeTruthy();
    expect(within(notFound).getByRole('link', { name: strings.notFound.toHome }).getAttribute('href')).toBe('/');
    expect(notFound.querySelector('main, .co-notfound__toolbar, img')).toBeNull();
    expect(within(notFound).queryByRole('button')).toBeNull();
    // The shell's own frame, once: one main (which holds the 404), one logo, one theme toggle.
    expect(document.querySelectorAll('main')).toHaveLength(1);
    expect(document.querySelector('main')?.contains(notFound)).toBe(true);
    expect(screen.getAllByRole('img', { name: PRODUCT_NAME })).toHaveLength(1);
    expect(document.querySelectorAll('[data-theme-toggle]')).toHaveLength(1);
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
  });

  it('shows no plugin entry in the Community Edition', async () => {
    stubFetch(editionRoutes(ADMIN, CE_EDITION));
    renderApp('/settings/edition', undefined, undefined, pageLoader().loadModule);
    expect(await screen.findByRole('heading', { level: 3, name: strings.editionPage.noPlugins })).toBeTruthy();
    const subnav = screen.getByRole('navigation', { name: strings.settingsNav.label });
    expect(within(subnav).getAllByRole('link')).toHaveLength(5);
    expect(within(await sidebar()).getAllByRole('link')).toHaveLength(9);
  });

  it('shows an error with a retry when the script does not load, and mounts after the retry', async () => {
    const user = userEvent.setup();
    stubFetch(editionRoutes(TECHNICIAN));
    const loader = pageLoader([SHIFT_NOTES_SCRIPT]);
    renderApp('/ext/shift-notes', undefined, undefined, loader.loadModule);
    const alert = await screen.findByRole('alert');
    expect(within(alert).getByRole('heading', { name: strings.extensions.failedTitle })).toBeTruthy();
    await user.click(within(alert).getByRole('button', { name: strings.states.retry }));
    // The retry asks for a new address, which this loader does not refuse.
    expect(await screen.findByText(`Page page.js?attempt=1 for ${TECHNICIAN.email}`)).toBeTruthy();
    expect(loader.loaded).toEqual([SHIFT_NOTES_SCRIPT, `${SHIFT_NOTES_SCRIPT}?attempt=1`]);
  });

  it('refuses a script without a mount function with its own sentence', async () => {
    stubFetch(editionRoutes(TECHNICIAN));
    renderApp('/ext/shift-notes', undefined, undefined, async () => ({ draw: () => undefined }));
    expect(await screen.findByRole('heading', { name: strings.extensions.noMountTitle })).toBeTruthy();
  });

  it('shows the edition error with its request id and a retry on a plugin page', async () => {
    const user = userEvent.setup();
    let attempt = 0;
    stubFetch({
      ...editionRoutes(TECHNICIAN),
      'GET /api/v1/edition': () => {
        attempt += 1;
        return attempt === 1
          ? { status: 500, body: { title: 'Internal Server Error', status: 500, request_id: 'req-edition-500' } }
          : { status: 200, body: PLUGIN_EDITION };
      },
    });
    renderApp('/ext/shift-notes', undefined, undefined, pageLoader().loadModule);
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('req-edition-500');
    await user.click(within(alert).getByRole('button', { name: strings.states.retry }));
    expect(await screen.findByText(`Page page.js for ${TECHNICIAN.email}`)).toBeTruthy();
  });
});
