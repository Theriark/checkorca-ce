import { expect, test } from '@playwright/test';

import { installNotificationsApi } from './fakeApi';
import { ADMIN, SCHEMES, WIDTHS, expectAccessible, expectNoHorizontalOverflow, setView, shot, stubApi, watchConsole } from './helpers';

for (const scheme of SCHEMES) {
  for (const width of WIDTHS) {
    test(`settings: digest, retention and the sub-navigation at ${width} px, ${scheme}`, async ({ page }) => {
      const errors = watchConsole(page);
      await stubApi(page, { me: ADMIN });
      await installNotificationsApi(page);
      await setView(page, width, scheme);
      await page.goto('/settings');
      await expect(page.getByRole('heading', { level: 1, name: 'Settings' })).toBeVisible();
      await expect(page.getByRole('heading', { level: 2, name: 'Daily digest' })).toBeVisible();
      const retention = page.getByTestId('retention-card');
      await expect(retention.getByRole('heading', { level: 2, name: 'Retention' })).toBeVisible();
      await expect(retention.getByRole('textbox', { name: 'Raw messages (days)', exact: true })).toHaveValue('30');
      await expect(retention.getByLabel('Results and history')).toHaveValue('90');
      await expect(retention.getByLabel('Audit log')).toHaveValue('365');
      await expect(retention).toContainText('23 to 3650');
      // Edition and Licences are built (C12-F): no later-phase card is left.
      await expect(page.getByRole('heading', { level: 2, name: 'Arrives in a later phase' })).toHaveCount(0);
      const subnav = page.getByRole('navigation', { name: 'Settings sections' });
      await expect(subnav.getByRole('link')).toHaveText(['General', 'Users', 'API tokens', 'Edition', 'Licences']);
      await expect(subnav.getByRole('link', { name: 'General' })).toHaveAttribute('aria-current', 'page');
      // Every section tab is in view: the row wraps on a phone, never hides
      // Licences past the edge.
      for (const link of await subnav.getByRole('link').all()) {
        await expect(link).toBeInViewport({ ratio: 1 });
      }
      expect(await subnav.evaluate((element) => element.scrollWidth - element.clientWidth)).toBeLessThanOrEqual(0);
      // The digest time on a 24-hour clock, as its help text says.
      const time = page.getByRole('textbox', { name: 'Digest time' });
      await expect(time).toHaveValue(/^([01]\d|2[0-3]):[0-5]\d$/);
      await expect(page.getByText('Local time in the zone below, 24-hour clock.')).toBeVisible();
      await expectNoHorizontalOverflow(page);
      await expectAccessible(page);
      await page.screenshot({ path: shot('settings', width, scheme), fullPage: width > 390 });
      if (width === 390) {
        // The phone capture is the viewport; the retention card gets its own.
        await retention.scrollIntoViewIfNeeded();
        await page.screenshot({ path: shot('settings-retention', width, scheme) });
      }
      expect(errors()).toEqual([]);
    });
  }
}

test('settings: retention refuses 22 days of results before sending, then saves 0 and 23 with the CSRF header', async ({ page }) => {
  const errors = watchConsole(page);
  await stubApi(page, { me: ADMIN });
  const store = await installNotificationsApi(page);
  await setView(page, 1440, 'light');
  await page.goto('/settings');
  const retention = page.getByTestId('retention-card');
  const results = retention.getByLabel('Results and history');
  await results.fill('22');
  await retention.getByRole('button', { name: 'Save retention' }).click();
  await expect(retention.getByRole('alert')).toContainText('Enter 0, or 23 to 3650 days');
  await expect(results).toBeFocused();
  await expect(results).toHaveAttribute('aria-invalid', 'true');
  expect(store.calls.filter((call) => call.method === 'PATCH')).toHaveLength(0);
  await expectAccessible(page);
  // The focus scrolled the page; a full-page capture starts from the top.
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: shot('settings-retention-invalid', 1440, 'light'), fullPage: true });

  // Keyboard only: fix the value, tab to the next fields and save with Enter.
  await results.fill('23');
  await page.keyboard.press('Tab');
  await expect(retention.getByLabel('Audit log')).toBeFocused();
  await retention.getByLabel('Raw messages').fill('0');
  await retention.getByLabel('Raw messages').press('Enter');
  await expect(page.locator('.co-toast--success')).toContainText('Retention saved');
  const patch = store.calls.find((call) => call.method === 'PATCH' && call.url === '/api/v1/settings');
  expect(JSON.parse(String(patch?.body))).toEqual({ retention_raw_days: 0, retention_results_days: 23 });
  expect(patch?.headers['x-csrf-token']).toBe(ADMIN.csrf_token);
  expect(store.settings.retention_results_days).toBe(23);
  expect(errors()).toEqual([]);
});

test("settings: the server's 422 for a retention field shows under that field", async ({ page }) => {
  const errors = watchConsole(page, [422]);
  await stubApi(page, { me: ADMIN });
  await installNotificationsApi(page);
  // The page checks the same rules, so this answer comes from a server that
  // refuses a value the form let through.
  await page.route('**/api/v1/settings', async (route) => {
    if (route.request().method() !== 'PATCH') {
      return route.fallback();
    }
    return route.fulfill({
      status: 422,
      headers: { 'content-type': 'application/problem+json' },
      body: JSON.stringify({
        type: 'about:blank',
        title: 'Invalid request',
        status: 422,
        detail: 'One or more fields are invalid.',
        request_id: 'req-7c41d2',
        errors: [{ field: 'body.retention_audit_days', message: 'Input should be less than or equal to 3650' }],
      }),
    });
  });
  await setView(page, 390, 'dark');
  await page.goto('/settings');
  const retention = page.getByTestId('retention-card');
  const audit = retention.getByLabel('Audit log');
  await audit.fill('400');
  await retention.getByRole('button', { name: 'Save retention' }).click();
  await expect(retention.getByText('Input should be less than or equal to 3650')).toBeVisible();
  await expect(audit).toBeFocused();
  await expect(audit).toHaveAttribute('aria-invalid', 'true');
  await expectNoHorizontalOverflow(page);
  await expectAccessible(page);
  await retention.scrollIntoViewIfNeeded();
  await page.screenshot({ path: shot('settings-retention-422', 390, 'dark') });
  expect(errors()).toEqual([]);
});
