/* The states pass of C12-F: every route under the shell shows a designed
   loading state while its requests are open, and a designed error state
   with the request id and a retry when the server fails. The empty states
   are covered route by route in the feature specs. Every API answer except
   the session fails or hangs here; the error state passes axe, and a few
   representative states are captured at 1440, 768 and 390 px in light and
   dark. */
import { expect, test, type Page, type Route } from '@playwright/test';

import { ADMIN, SCHEMES, WIDTHS, expectAccessible, expectNoHorizontalOverflow, setView, shot, stubApi, watchConsole } from './helpers';

const REQUEST_ID = 'req-states-500';

const ROUTES: readonly { readonly name: string; readonly path: string; readonly heading: string; readonly loads: boolean }[] = [
  { name: 'morning-check', path: '/', heading: 'Morning check', loads: true },
  { name: 'clients', path: '/clients', heading: 'Clients', loads: true },
  { name: 'client-detail', path: '/clients/c1000000-0000-4000-8000-000000000001', heading: 'Clients', loads: true },
  { name: 'jobs', path: '/jobs', heading: 'Jobs', loads: true },
  { name: 'job-detail', path: '/jobs/j1000000-0000-4000-8000-000000000001', heading: 'Jobs', loads: true },
  { name: 'unmatched', path: '/unmatched', heading: 'Unmatched', loads: true },
  { name: 'inboxes', path: '/inboxes', heading: 'Inboxes', loads: true },
  { name: 'messages', path: '/messages', heading: 'Messages', loads: true },
  { name: 'message-detail', path: '/messages/m1000000-0000-4000-8000-000000000001', heading: 'Messages', loads: true },
  { name: 'parsers', path: '/parsers', heading: 'Parsers', loads: true },
  { name: 'pack-detail', path: '/parsers/packs/generic-keywords', heading: 'Parsers', loads: true },
  { name: 'bench', path: '/parsers/bench', heading: 'Test bench', loads: false },
  { name: 'notifications', path: '/notifications', heading: 'Notifications', loads: true },
  { name: 'system', path: '/system', heading: 'System', loads: true },
  { name: 'settings', path: '/settings', heading: 'Settings', loads: true },
  { name: 'settings-users', path: '/settings/users', heading: 'Users', loads: true },
  { name: 'settings-tokens', path: '/settings/tokens', heading: 'API tokens', loads: true },
  { name: 'settings-edition', path: '/settings/edition', heading: 'Edition', loads: true },
  { name: 'settings-licences', path: '/settings/licences', heading: 'Licences', loads: true },
  { name: 'extension', path: '/ext/shift-notes', heading: 'Plugin page', loads: true },
];

/** Everything under /api/v1 but the session either waits (hold) or answers
 *  a 500 problem carrying a request id (fail). Requests held for a page that
 *  was left are dropped after the next navigation, so none reaches the
 *  preview server. */
async function controlApi(page: Page) {
  let mode: 'hold' | 'fail' = 'fail';
  const held: Route[] = [];
  await page.route(
    (url) => url.pathname.startsWith('/api/v1/') && !url.pathname.startsWith('/api/v1/auth/'),
    (route) => {
      if (mode === 'hold') {
        held.push(route);
        return;
      }
      return route.fulfill({
        status: 500,
        headers: { 'content-type': 'application/problem+json', 'x-request-id': REQUEST_ID },
        body: JSON.stringify({ title: 'Internal Server Error', status: 500, detail: 'The database did not answer in time.', request_id: REQUEST_ID }),
      });
    },
  );
  return {
    /** Sets the mode and opens the path, then drops what the last page held. */
    async open(next: 'hold' | 'fail', path: string) {
      mode = next;
      const stale = held.splice(0);
      await page.goto(path);
      await Promise.all(stale.map((route) => route.abort().catch(() => undefined)));
    },
  };
}

async function expectErrorState(page: Page, name: string) {
  if (name === 'bench') {
    // The bench loads nothing; its error comes from a run.
    await page.getByRole('button', { name: 'Load a failure report' }).click();
    await page.getByRole('button', { name: 'Run the packs' }).click();
  }
  const alert = page.getByRole('alert').filter({ hasText: REQUEST_ID }).first();
  await expect(alert).toBeVisible();
  await expect(alert.getByRole('button', { name: 'Try again' })).toBeVisible();
}

test('states pass: every route shows a loading state, then an error with the request id and a retry', async ({ page }) => {
  test.setTimeout(180_000);
  const errors = watchConsole(page, [500]);
  await stubApi(page, { me: ADMIN });
  await setView(page, 1440, 'light');
  const api = await controlApi(page);
  for (const route of ROUTES) {
    await test.step(`${route.path}: loading`, async () => {
      await api.open('hold', route.path);
      if (route.loads) {
        await expect(page.locator('[aria-busy="true"]').first()).toBeVisible();
      } else {
        await expect(page.getByRole('heading', { level: 1, name: route.heading })).toBeVisible();
      }
    });
    await test.step(`${route.path}: error`, async () => {
      await api.open('fail', route.path);
      await expect(page.getByRole('heading', { level: 1, name: route.heading })).toBeVisible();
      await expectErrorState(page, route.name);
      await expectNoHorizontalOverflow(page);
      await expectAccessible(page);
      await page.screenshot({ path: shot(`states-error-${route.name}`, 1440, 'light'), fullPage: true });
    });
  }
  expect(errors()).toEqual([]);
});

test('states pass: the retry runs the request again and shows the data', async ({ page }) => {
  const errors = watchConsole(page, [500]);
  await stubApi(page, { me: ADMIN });
  await setView(page, 1440, 'light');
  let fail = true;
  await page.route('**/api/v1/edition/licences', (route) =>
    fail
      ? route.fulfill({ status: 500, headers: { 'content-type': 'application/problem+json' }, body: JSON.stringify({ title: 'Internal Server Error', status: 500, request_id: REQUEST_ID }) })
      : route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([{ name: 'LICENSE', text: 'MIT License\n' }]) }),
  );
  await page.goto('/settings/licences');
  const alert = page.getByRole('alert');
  await expect(alert).toContainText(REQUEST_ID);
  fail = false;
  await alert.getByRole('button', { name: 'Try again' }).click();
  await expect(page.getByRole('heading', { level: 2, name: 'LICENSE' })).toBeVisible();
  expect(errors()).toEqual([]);
});

for (const scheme of SCHEMES) {
  for (const width of WIDTHS) {
    test(`states pass: representative loading and error states at ${width} px, ${scheme}`, async ({ page }) => {
      const errors = watchConsole(page, [500]);
      await stubApi(page, { me: ADMIN });
      await setView(page, width, scheme);
      const api = await controlApi(page);
      await api.open('hold', '/settings/edition');
      await expect(page.locator('[aria-busy="true"]').first()).toBeVisible();
      await expectNoHorizontalOverflow(page);
      await page.screenshot({ path: shot('states-loading-edition', width, scheme) });

      for (const [name, path] of [
        ['clients', '/clients'],
        ['edition', '/settings/edition'],
        ['licences', '/settings/licences'],
      ] as const) {
        await api.open('fail', path);
        await expectErrorState(page, name);
        await expectNoHorizontalOverflow(page);
        await expectAccessible(page);
        await page.screenshot({ path: shot(`states-error-${name}`, width, scheme) });
      }
      expect(errors()).toEqual([]);
    });
  }
}
