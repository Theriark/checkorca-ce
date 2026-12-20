/* Users and API tokens (C11-F): the four flows of the amendment, axe on
   every state, and screenshots of both pages at 1440, 768 and 390 px in
   light and dark. Synthetic data only; the token value is made up. */
import { expect, test, type Page } from '@playwright/test';

import { ADMIN_USER, FAKE_TOKEN_VALUE, SEED_TOKENS, TECHNICIAN_TOKENS, installAccessApi, installFakeApi } from './fakeApi';
import { installDashboardApi } from './fakeDashboard';
import { ADMIN, PW_AGAIN, SCHEMES, TECHNICIAN, WIDTHS, dataRows, dataTable, expectAccessible, expectHeadingOrder, expectNoCutColumns, expectNoHorizontalOverflow, setView, shot, stubApi, watchConsole, ROWS } from './helpers';

const USERS_TABLE = 'Users with their role, state and creation date';
const TOKENS_TABLE = 'API tokens with their scope, creator, use and state';

async function expectValueGone(page: Page) {
  expect(await page.content()).not.toContain(FAKE_TOKEN_VALUE);
  expect(page.url()).not.toContain(FAKE_TOKEN_VALUE);
  const stored = await page.evaluate(() => JSON.stringify([{ ...window.localStorage }, { ...window.sessionStorage }]));
  expect(stored).not.toContain(FAKE_TOKEN_VALUE);
}

for (const scheme of SCHEMES) {
  for (const width of WIDTHS) {
    test(`settings users and tokens with data, add-user dialog and token reveal at ${width} px, ${scheme}`, async ({ page }) => {
      const errors = watchConsole(page);
      await stubApi(page, { me: ADMIN });
      await installAccessApi(page);
      await setView(page, width, scheme);

      await page.goto('/settings/users');
      await expect(page.getByRole('heading', { level: 1, name: 'Users' })).toBeVisible();
      const subnav = page.getByRole('navigation', { name: 'Settings sections' });
      await expect(subnav.getByRole('link', { name: 'Users' })).toHaveAttribute('aria-current', 'page');
      const users = dataTable(page, USERS_TABLE);
      await expect(dataRows(users)).toHaveCount(5);
      await expect(page.getByText('5 users')).toBeVisible();
      await expect(dataRows(users).filter({ hasText: ADMIN_USER.email })).toContainText('You');
      await expect(dataRows(users).filter({ hasText: 'former.tech@example.com' })).toContainText('Disabled');
      await expect(dataRows(users).filter({ hasText: 'locked.out@example.com' })).toContainText('Locked until');
      await expectNoCutColumns(page);
      await expectNoHorizontalOverflow(page);
      await expectAccessible(page);
      await page.screenshot({ path: shot('settings-users', width, scheme), fullPage: width > 390 });

      await page.getByRole('button', { name: 'Add user' }).first().click();
      const add = page.getByRole('dialog', { name: 'Add user' });
      await expect(add.getByLabel('E-mail address')).toBeFocused();
      await expect(add.getByText('The person signs in with this address and password. An admin can set a new password later from this list.')).toBeVisible();
      await add.getByLabel('E-mail address').fill('new.tech@example.com');
      await add.getByLabel('Initial password').fill('short');
      await add.getByRole('button', { name: 'Add user' }).click();
      await expect(add.getByText('Use at least 12 characters.')).toBeVisible();
      await expectNoHorizontalOverflow(page);
      await expectAccessible(page);
      await page.screenshot({ path: shot('settings-users-add', width, scheme) });
      await page.keyboard.press('Escape');
      await expect(add).toBeHidden();

      await subnav.getByRole('link', { name: 'API tokens' }).click();
      await expect(page.getByRole('heading', { level: 1, name: 'API tokens' })).toBeVisible();
      const tokens = dataTable(page, TOKENS_TABLE);
      await expect(dataRows(tokens)).toHaveCount(3);
      await expect(page.getByText('3 tokens, 2 active')).toBeVisible();
      await expect(dataRows(tokens).filter({ hasText: 'Old laptop script' })).toContainText('Revoked');
      await expect(dataRows(tokens).filter({ hasText: 'Grafana morning board' })).toContainText('night.shift@example.com');
      await expectNoCutColumns(page);
      await expectNoHorizontalOverflow(page);
      await expectAccessible(page);
      await page.screenshot({ path: shot('settings-tokens', width, scheme), fullPage: width > 390 });

      await page.getByRole('button', { name: 'New token' }).first().click();
      const dialog = page.getByRole('dialog', { name: 'New API token' });
      await dialog.getByLabel('Label').fill('Nightly report export');
      await dialog.getByRole('radio', { name: /Read/ }).click();
      await expectAccessible(page);
      await page.screenshot({ path: shot('settings-tokens-new', width, scheme) });
      await dialog.getByRole('button', { name: 'Create token' }).click();
      const reveal = page.getByRole('dialog', { name: 'Copy your new token' });
      await expect(reveal.getByText('This is the only time the token is shown')).toBeVisible();
      await expect(reveal.getByLabel('Token', { exact: true })).toHaveValue(FAKE_TOKEN_VALUE);
      // Wait for the toast to settle so the shot is stable.
      await expect(page.locator('.co-toast--success')).toContainText('Token created');
      await expectNoHorizontalOverflow(page);
      await expectAccessible(page);
      await page.screenshot({ path: shot('settings-tokens-reveal', width, scheme) });
      await reveal.getByRole('button', { name: 'I have copied it, close' }).click();
      await expect(reveal).toBeHidden();
      await expectValueGone(page);
      expect(errors()).toEqual([]);
    });

    test(`settings users and tokens: empty, error and the technician's Admins only at ${width} px, ${scheme}`, async ({ page }) => {
      const errors = watchConsole(page, [500]);
      await stubApi(page, { me: ADMIN });
      await installAccessApi(page, { users: [], tokens: [] });
      await setView(page, width, scheme);

      await page.goto('/settings/users');
      await expect(page.getByRole('heading', { level: 3, name: 'No users yet' })).toBeVisible();
      await expectNoHorizontalOverflow(page);
      await expectAccessible(page);
      await page.screenshot({ path: shot('settings-users-empty', width, scheme) });
      await page.goto('/settings/tokens');
      await expect(page.getByRole('heading', { level: 3, name: 'No API tokens yet' })).toBeVisible();
      await expect(page.locator('.co-empty').getByRole('button', { name: 'New token' })).toBeVisible();
      await expectNoHorizontalOverflow(page);
      await expectAccessible(page);
      await page.screenshot({ path: shot('settings-tokens-empty', width, scheme) });

      const failure = (requestId: string) => ({
        status: 500,
        headers: { 'content-type': 'application/problem+json' },
        body: JSON.stringify({ title: 'Internal Server Error', status: 500, detail: 'The database did not answer in time.', request_id: requestId }),
      });
      await page.route('**/api/v1/users?**', (route) => route.fulfill(failure('req-7c41d2-users-500')));
      await page.route('**/api/v1/tokens?**', (route) => route.fulfill(failure('req-7c41d2-tokens-500')));
      await page.goto('/settings/users');
      await expect(page.getByRole('alert')).toContainText('req-7c41d2-users-500');
      await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible();
      await expectNoHorizontalOverflow(page);
      await expectAccessible(page);
      await page.screenshot({ path: shot('settings-users-error', width, scheme) });
      await page.goto('/settings/tokens');
      await expect(page.getByRole('alert')).toContainText('req-7c41d2-tokens-500');
      await expectAccessible(page);
      await page.screenshot({ path: shot('settings-tokens-error', width, scheme) });
      expect(errors()).toEqual([]);
    });

    test(`settings users and tokens: a technician sees Admins only at ${width} px, ${scheme}`, async ({ page }) => {
      const errors = watchConsole(page);
      await stubApi(page, { me: TECHNICIAN });
      await installAccessApi(page, { role: 'technician' });
      await setView(page, width, scheme);
      for (const [path, name] of [
        ['/settings/users', 'users'],
        ['/settings/tokens', 'tokens'],
      ] as const) {
        await page.goto(path);
        await expect(page.getByRole('heading', { level: 2, name: 'Admins only' })).toBeVisible();
        await expect(page.getByRole('link', { name: 'Go to the morning check' })).toBeVisible();
        await expectNoHorizontalOverflow(page);
        await expectAccessible(page);
        await expectHeadingOrder(page);
        await page.screenshot({ path: shot(`settings-${name}-admins-only`, width, scheme) });
      }
      expect(errors()).toEqual([]);
    });
  }
}

test('admin adds a technician, then disables and re-enables it', async ({ page }) => {
  const errors = watchConsole(page);
  await stubApi(page, { me: ADMIN });
  const store = await installAccessApi(page);
  await setView(page, 1440, 'light');
  await page.goto('/settings/users');
  const table = dataTable(page, USERS_TABLE);
  await expect(table.locator(ROWS)).toHaveCount(5);

  await page.getByRole('button', { name: 'Add user' }).first().click();
  const add = page.getByRole('dialog', { name: 'Add user' });
  await add.getByLabel('E-mail address').fill('new.tech@example.com');
  await expect(add.getByRole('radio', { name: /Technician/ })).toHaveAttribute('aria-checked', 'true');
  await add.getByLabel('Initial password').fill(PW_AGAIN);
  await add.getByRole('button', { name: 'Add user' }).click();
  await expect(add).toBeHidden();
  await expect(page.locator('.co-toast--success')).toContainText('User added');
  const row = table.locator(ROWS).filter({ hasText: 'new.tech@example.com' });
  await expect(row).toContainText('Technician');
  await expect(row).toContainText('Active');
  const created = store.calls.find((call) => call.method === 'POST');
  expect(JSON.parse(created?.body ?? '{}')).toMatchObject({ email: 'new.tech@example.com', role: 'technician' });

  await row.getByRole('button', { name: 'Actions for new.tech@example.com' }).click();
  await page.getByRole('menuitem', { name: 'Disable' }).click();
  const confirm = page.getByRole('dialog', { name: 'Disable new.tech@example.com?' });
  await expectAccessible(page);
  await confirm.getByRole('button', { name: 'Disable account' }).click();
  await expect(confirm).toBeHidden();
  await expect(row).toContainText('Disabled');

  await row.getByRole('button', { name: 'Actions for new.tech@example.com' }).click();
  await page.getByRole('menuitem', { name: 'Enable' }).click();
  await expect(row).toContainText('Active');
  await expect(page.locator('.co-toast--success').last()).toContainText('Account enabled');
  const patches = store.calls.filter((call) => call.method === 'PATCH').map((call) => JSON.parse(call.body ?? '{}'));
  expect(patches).toEqual([{ disabled: true }, { disabled: false }]);

  // The signed-in admin's own row offers no demote, disable or delete.
  await table.locator(ROWS).filter({ hasText: ADMIN_USER.email }).getByRole('button', { name: `Actions for ${ADMIN_USER.email}` }).click();
  await expect(page.getByRole('menuitem', { name: 'Make technician' })).toHaveAttribute('aria-disabled', 'true');
  await expect(page.getByRole('menuitem', { name: 'Disable' })).toHaveAttribute('aria-disabled', 'true');
  await expect(page.getByRole('menuitem', { name: 'Delete' })).toHaveAttribute('aria-disabled', 'true');
  await page.keyboard.press('Escape');
  expect(errors()).toEqual([]);
});

test('admin creates a read token: shown once, copy works, gone after close and reload', async ({ page }) => {
  const errors = watchConsole(page);
  await page.context().grantPermissions(['clipboard-read', 'clipboard-write']);
  await stubApi(page, { me: ADMIN });
  const store = await installAccessApi(page);
  await setView(page, 1440, 'light');
  await page.goto('/settings/tokens');
  await expect(dataTable(page, TOKENS_TABLE).locator(ROWS)).toHaveCount(3);

  await page.getByRole('button', { name: 'New token' }).first().click();
  const dialog = page.getByRole('dialog', { name: 'New API token' });
  await dialog.getByLabel('Label').fill('Nightly report export');
  await dialog.getByRole('radio', { name: /Read/ }).click();
  await dialog.getByRole('button', { name: 'Create token' }).click();
  const reveal = page.getByRole('dialog', { name: 'Copy your new token' });
  await expect(reveal.getByText('This is the only time the token is shown')).toBeVisible();
  const value = reveal.getByLabel('Token', { exact: true });
  await expect(value).toHaveValue(FAKE_TOKEN_VALUE);
  // JetBrains Mono for the value.
  expect(await value.evaluate((element) => getComputedStyle(element).fontFamily)).toMatch(/JetBrains Mono/);
  expect(JSON.parse(store.calls.find((call) => call.method === 'POST')?.body ?? '{}')).toEqual({ label: 'Nightly report export', scope: 'read' });

  await reveal.getByRole('button', { name: 'Copy' }).click();
  await expect(page.locator('.co-toast--success').filter({ hasText: 'Copied to the clipboard' })).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(FAKE_TOKEN_VALUE);
  // Leave nothing behind on the shared clipboard of the test browser.
  await page.evaluate(() => navigator.clipboard.writeText(''));

  await reveal.getByRole('button', { name: 'I have copied it, close' }).click();
  await expect(reveal).toBeHidden();
  const row = dataTable(page, TOKENS_TABLE).locator(ROWS).filter({ hasText: 'Nightly report export' });
  await expect(row).toContainText('Read');
  await expect(row).toContainText('Active');
  await expectValueGone(page);

  await page.reload();
  await expect(dataTable(page, TOKENS_TABLE).locator(ROWS)).toHaveCount(4);
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expectValueGone(page);
  expect(errors()).toEqual([]);
});

test('admin revokes a token and it stays listed as revoked', async ({ page }) => {
  const errors = watchConsole(page);
  await stubApi(page, { me: ADMIN });
  const store = await installAccessApi(page);
  await setView(page, 1440, 'dark');
  await page.goto('/settings/tokens');
  const table = dataTable(page, TOKENS_TABLE);
  const row = table.locator(ROWS).filter({ hasText: 'Veeam post-job script on HV-02' });
  await expect(row).toContainText('Active');
  await row.getByRole('button', { name: 'Revoke Veeam post-job script on HV-02' }).click();
  const confirm = page.getByRole('dialog', { name: 'Revoke Veeam post-job script on HV-02?' });
  await expect(confirm).toContainText('stops working at once');
  await expectAccessible(page);
  await page.screenshot({ path: shot('settings-tokens-revoke', 1440, 'dark') });
  await confirm.getByRole('button', { name: 'Revoke token' }).click();
  await expect(confirm).toBeHidden();
  await expect(page.locator('.co-toast--success')).toContainText('Token revoked');
  await expect(row).toContainText('Revoked');
  await expect(row.getByRole('button', { name: /Revoke/ })).toHaveCount(0);
  await expect(table.locator(ROWS)).toHaveCount(3);
  await expect(page.getByText('3 tokens, 1 active')).toBeVisible();
  expect(store.calls.filter((call) => call.method === 'DELETE').map((call) => call.url)).toEqual(['/api/v1/tokens/t1000000-0000-4000-8000-000000000001']);
  expect(errors()).toEqual([]);
});

test('a technician has no Users or Tokens entry, sees Admins only by address, and the API answers 403', async ({ page }) => {
  const errors = watchConsole(page, [403]);
  await stubApi(page, { me: TECHNICIAN });
  const store = await installAccessApi(page, { role: 'technician' });
  // The morning check behind "/" reads the dashboard routes.
  await installDashboardApi(page, { fake: await installFakeApi(page) });
  await setView(page, 1440, 'light');
  await page.goto('/');
  const nav = page.getByRole('navigation', { name: 'Main navigation' });
  await expect(nav.getByRole('link', { name: 'Clients' })).toBeVisible();
  for (const name of ['Users', 'API tokens']) {
    await expect(nav.getByRole('link', { name, exact: true })).toHaveCount(0);
  }
  // Settings leads a technician to Edition; Users and API tokens stay admin only.
  await expect(nav.getByRole('link', { name: 'Settings', exact: true })).toHaveAttribute('href', '/settings/edition');

  for (const path of ['/settings/users', '/settings/tokens']) {
    await page.goto(path);
    await expect(page.getByRole('heading', { level: 2, name: 'Admins only' })).toBeVisible();
    await expect(page.getByRole('table')).toHaveCount(0);
    await expect(page.locator('.co-cards')).toHaveCount(0);
    await expect(page.getByRole('navigation', { name: 'Settings sections' }).getByRole('link')).toHaveText(['Edition', 'Licences']);
    await expectAccessible(page);
  }
  // The page never asked; the API refuses a technician anyway.
  expect(store.calls).toEqual([]);
  const statuses = await page.evaluate(async () => [(await fetch('/api/v1/users')).status, (await fetch('/api/v1/tokens')).status]);
  expect(statuses).toEqual([403, 403]);
  await page.getByRole('link', { name: 'Go to the morning check' }).click();
  await expect(page).toHaveURL(/\/$/);
  expect(errors()).toEqual([]);
});

// C11-S finding 4: a disable or delete answers the tokens that user made and
// that still work; the result names them and leads to API tokens.
const TECH_EMAIL = 'checkorca.technician@example.com';
const LEFT_LABELS = ['Datto RMM nightly export', 'Hyper-V host HV-03 post-job script', 'Synology Hyper Backup forwarder at Harbourside Dental'];

for (const scheme of SCHEMES) {
  for (const width of WIDTHS) {
    test(`settings users: disable and delete name the API tokens still active at ${width} px, ${scheme}`, async ({ page }) => {
      const errors = watchConsole(page);
      await stubApi(page, { me: ADMIN });
      const store = await installAccessApi(page, { tokens: [...SEED_TOKENS, ...TECHNICIAN_TOKENS] });
      await setView(page, width, scheme);
      await page.goto('/settings/users');
      const table = dataTable(page, USERS_TABLE);
      const row = table.locator(ROWS).filter({ hasText: TECH_EMAIL });

      await row.getByRole('button', { name: `Actions for ${TECH_EMAIL}` }).click();
      await page.getByRole('menuitem', { name: 'Disable' }).click();
      const confirm = page.getByRole('dialog', { name: `Disable ${TECH_EMAIL}?` });
      await expect(confirm).toContainText('API tokens it created keep working.');
      await confirm.getByRole('button', { name: 'Disable account' }).click();
      const disabled = page.getByRole('dialog', { name: 'Account disabled' });
      await expect(disabled).toContainText(`${TECH_EMAIL} can no longer sign in.`);
      await expect(disabled.locator('.co-alert--warning')).toContainText('3 API tokens made by this user are still active');
      const list = disabled.getByRole('list', { name: 'Active tokens made by this user' });
      await expect(list.locator('.co-tokensleft__label')).toHaveText(LEFT_LABELS);
      await expect(list.locator('.co-kind')).toHaveText(['Read', 'Ingest', 'Ingest']);
      await expect(disabled.getByRole('link', { name: 'Revoke them in API tokens' })).toHaveAttribute('href', '/settings/tokens');
      await expectNoHorizontalOverflow(page);
      await expectAccessible(page);
      await page.screenshot({ path: shot('settings-users-disable-tokens', width, scheme) });
      await disabled.getByRole('button', { name: 'Close' }).last().click();
      await expect(disabled).toBeHidden();
      await expect(row).toContainText('Disabled');

      await row.getByRole('button', { name: `Actions for ${TECH_EMAIL}` }).click();
      await page.getByRole('menuitem', { name: 'Delete' }).click();
      const remove = page.getByRole('dialog', { name: `Delete ${TECH_EMAIL}?` });
      await remove.getByRole('button', { name: 'Delete' }).click();
      const deleted = page.getByRole('dialog', { name: 'User deleted' });
      await expect(deleted).toContainText(`${TECH_EMAIL} and its sessions are removed.`);
      await expect(deleted.getByRole('list', { name: 'Active tokens made by this user' }).locator('.co-tokensleft__label')).toHaveText(LEFT_LABELS);
      expect(store.users.some((item) => item.email === TECH_EMAIL)).toBe(false);
      await expectNoHorizontalOverflow(page);
      await expectAccessible(page);
      await page.screenshot({ path: shot('settings-users-delete-tokens', width, scheme) });

      // The link leads to API tokens, where the three still work, now without a creator.
      await deleted.getByRole('link', { name: 'Revoke them in API tokens' }).click();
      await expect(page.getByRole('heading', { level: 1, name: 'API tokens' })).toBeVisible();
      await expect(page.getByRole('dialog')).toHaveCount(0);
      const tokens = dataTable(page, TOKENS_TABLE);
      for (const label of LEFT_LABELS) {
        await expect(tokens.locator(ROWS).filter({ hasText: label })).toContainText('Active');
      }
      expect(store.calls.filter((call) => call.method === 'DELETE').map((call) => call.url)).toEqual(['/api/v1/users/22222222-2222-4222-8222-222222222222']);
      expect(errors()).toEqual([]);
    });
  }
}

test('settings users: a disable or delete that leaves no active token closes with a toast and says nothing more', async ({ page }) => {
  const errors = watchConsole(page);
  await stubApi(page, { me: ADMIN });
  await installAccessApi(page);
  await setView(page, 1440, 'light');
  await page.goto('/settings/users');
  const table = dataTable(page, USERS_TABLE);
  // locked.out made no token; former.tech neither.
  await table.locator(ROWS).filter({ hasText: 'locked.out@example.com' }).getByRole('button', { name: 'Actions for locked.out@example.com' }).click();
  await page.getByRole('menuitem', { name: 'Disable' }).click();
  await page.getByRole('dialog', { name: 'Disable locked.out@example.com?' }).getByRole('button', { name: 'Disable account' }).click();
  await expect(page.locator('.co-toast--success')).toContainText('Account disabled');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await table.locator(ROWS).filter({ hasText: 'former.tech@example.com' }).getByRole('button', { name: 'Actions for former.tech@example.com' }).click();
  await page.getByRole('menuitem', { name: 'Delete' }).click();
  await page.getByRole('dialog', { name: 'Delete former.tech@example.com?' }).getByRole('button', { name: 'Delete' }).click();
  await expect(page.locator('.co-toast--success').last()).toContainText('User deleted');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.getByText(/API tokens? made by this user/)).toHaveCount(0);
  expect(errors()).toEqual([]);
});
