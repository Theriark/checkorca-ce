/* Edition, Licences and the server plugin pages (C12-F): axe on every
   state, no sideways scroll at any width, and screenshots of Edition (no
   plugin and with plugins), Licences and the technician's view at 1440, 768
   and 390 px in light and dark. The plugins are the test-only ones of
   fakeEdition.ts, served by this run only. */
import { expect, test } from '@playwright/test';

import { CE_EDITION, PLUGIN_EDITION, installEditionApi } from './fakeEdition';
import { ADMIN, SCHEMES, TECHNICIAN, WIDTHS, expectAccessible, expectNoContainerOverflow, expectNoHorizontalOverflow, setView, shot, stubApi, watchConsole } from './helpers';

for (const scheme of SCHEMES) {
  for (const width of WIDTHS) {
    test(`edition: Community with no plugin, then with plugins, at ${width} px, ${scheme}`, async ({ page }) => {
      const errors = watchConsole(page);
      await stubApi(page, { me: ADMIN });
      await installEditionApi(page, { edition: CE_EDITION });
      await setView(page, width, scheme);
      await page.goto('/settings/edition');
      await expect(page.getByRole('heading', { level: 1, name: 'Edition' })).toBeVisible();
      const card = page.getByTestId('edition-card');
      await expect(card.getByRole('heading', { level: 2, name: 'Community Edition' })).toBeVisible();
      await expect(card.getByTestId('edition-level')).toHaveText('1');
      await expect(page.getByText(/other editions/i)).toHaveCount(1);
      await expect(page.getByRole('heading', { level: 3, name: 'No plugins' })).toBeVisible();
      await expect(page.getByRole('navigation', { name: 'Settings sections' }).getByRole('link', { name: 'Edition' })).toHaveAttribute('aria-current', 'page');
      await expect.poll(() => card.locator('img').evaluate((image: HTMLImageElement) => image.complete && image.naturalWidth > 0)).toBe(true);
      await expectNoHorizontalOverflow(page);
      await expectNoContainerOverflow(page, ['.co-edition', '.co-edition__fact']);
      await expectAccessible(page);
      await page.screenshot({ path: shot('edition-empty', width, scheme), fullPage: width > 390 });

      await installEditionApi(page, { edition: PLUGIN_EDITION });
      await page.reload();
      const rows = page.getByTestId('plugin-row');
      await expect(rows).toHaveCount(2);
      await expect(rows.nth(0)).toContainText('shift-notes');
      await expect(rows.nth(0).getByTestId('plugin-status')).toHaveText('Loaded');
      await expect(rows.nth(1).getByTestId('plugin-status')).toHaveText('Refused');
      await expect(rows.nth(1)).toContainText('it was built for extension API level 2; this is level 1');
      await expect(page.getByText('1 loaded, 1 refused')).toBeVisible();
      // The loaded plugin's pages: one in the sidebar (or the More sheet),
      // the admin one in the Settings sub-navigation; the refused plugin's
      // page nowhere.
      await expect(page.getByRole('navigation', { name: 'Settings sections' }).getByRole('link', { name: 'Escalation matrix' })).toBeVisible();
      if (width !== 390) {
        await expect(page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Shift notes' })).toBeVisible();
      }
      await expect(page.getByRole('link', { name: 'Ticket queue' })).toHaveCount(0);
      await expectNoHorizontalOverflow(page);
      await expectNoContainerOverflow(page, ['.co-plugin']);
      await expectAccessible(page);
      await page.screenshot({ path: shot('edition-plugins', width, scheme), fullPage: width > 390 });
      if (width === 390) {
        // The phone capture is the viewport; the plugin list gets its own.
        await page.getByTestId('plugins-card').scrollIntoViewIfNeeded();
        await page.screenshot({ path: shot('edition-plugins-list', width, scheme) });
      }
      expect(errors()).toEqual([]);
    });

    test(`licences: three notices, in-page links and wrapped text at ${width} px, ${scheme}`, async ({ page }) => {
      const errors = watchConsole(page);
      await stubApi(page, { me: ADMIN });
      await installEditionApi(page);
      await setView(page, width, scheme);
      await page.goto('/settings/licences');
      await expect(page.getByRole('heading', { level: 1, name: 'Licences' })).toBeVisible();
      const notices = page.getByTestId('licence-notice');
      await expect(notices).toHaveCount(3);
      await expect(notices.getByRole('heading', { level: 2 })).toHaveText(['LICENSE', 'NOTICE', 'THIRD_PARTY_NOTICES']);
      const third = page.getByRole('region', { name: 'Text of THIRD_PARTY_NOTICES' });
      // The long text scrolls inside its own panel, never the page sideways.
      expect(await third.evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(true);
      expect(await third.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
      await expectNoHorizontalOverflow(page);
      await expectNoContainerOverflow(page, ['.co-licences__notice', '.co-licences__contents']);
      await expectAccessible(page);
      await page.screenshot({ path: shot('licences', width, scheme), fullPage: width > 390 });

      const contents = page.getByRole('navigation', { name: 'On this page' });
      await contents.getByRole('link', { name: /THIRD_PARTY_NOTICES/ }).click();
      const heading = page.getByRole('heading', { level: 2, name: 'THIRD_PARTY_NOTICES' });
      await expect(heading).toBeFocused();
      await expect(heading).toBeInViewport();
      await page.screenshot({ path: shot('licences-third-party', width, scheme) });
      await notices.nth(2).getByRole('link', { name: 'Back to the top' }).click();
      await expect(page.getByRole('heading', { level: 2, name: 'On this page' })).toBeFocused();
      expect(new URL(page.url()).pathname).toBe('/settings/licences');
      expect(errors()).toEqual([]);
    });

    test(`technician: Edition and Licences in Settings, the reader plugin page, no admin page, at ${width} px, ${scheme}`, async ({ page }) => {
      const errors = watchConsole(page);
      await stubApi(page, { me: TECHNICIAN });
      await installEditionApi(page, { edition: PLUGIN_EDITION });
      await setView(page, width, scheme);
      await page.goto('/settings/edition');
      await expect(page.getByTestId('plugin-row')).toHaveCount(2);
      const subnav = page.getByRole('navigation', { name: 'Settings sections' });
      await expect(subnav.getByRole('link')).toHaveText(['Edition', 'Licences']);
      if (width !== 390) {
        const sidebar = page.getByRole('navigation', { name: 'Main navigation' });
        await expect(sidebar.getByRole('link', { name: 'Settings' })).toHaveAttribute('aria-current', 'page');
        await expect(sidebar.getByRole('link', { name: 'Shift notes' })).toBeVisible();
      }
      await expectNoHorizontalOverflow(page);
      await expectAccessible(page);
      await page.screenshot({ path: shot('edition-technician', width, scheme), fullPage: width > 390 });

      await page.goto('/ext/shift-notes');
      await expect(page.getByRole('heading', { level: 1, name: 'Shift notes' })).toBeVisible();
      await expect(page.getByTestId('extension-host')).toContainText(`Signed in as ${TECHNICIAN.email} (technician).`);
      await expectNoHorizontalOverflow(page);
      await expectAccessible(page);
      await page.screenshot({ path: shot('extension-page', width, scheme), fullPage: width > 390 });

      expect(errors()).toEqual([]);
    });

    test(`technician: the in-shell 404 for an admin plugin page and an unknown one at ${width} px, ${scheme}`, async ({ page }) => {
      const errors = watchConsole(page);
      await stubApi(page, { me: TECHNICIAN });
      await installEditionApi(page, { edition: PLUGIN_EDITION });
      await setView(page, width, scheme);
      for (const [path, name, reason] of [
        ['/ext/shift-board', 'not-found-admin-page', 'This section is for admins.'],
        ['/ext/no-such-ext', 'not-found-unknown-page', 'No installed plugin has a page at this address.'],
      ] as const) {
        await page.goto(path);
        const notFound = page.getByTestId('not-found');
        await expect(notFound.getByRole('heading', { level: 1, name: 'Page not found' })).toBeVisible();
        await expect(notFound.getByText(reason)).toBeVisible();
        await expect(notFound.getByRole('link', { name: 'Go to the morning check' })).toHaveAttribute('href', '/');
        // The shell's frame, once: one main landmark, one logo, one theme toggle.
        await expect(page.getByRole('main')).toHaveCount(1);
        await expect(page.getByRole('main')).toContainText('Page not found');
        await expect(page.getByRole('img', { name: 'Checkorca-CE' })).toHaveCount(1);
        await expect(page.locator('[data-theme-toggle]')).toHaveCount(1);
        await expect(page.getByRole('heading', { level: 1 })).toHaveCount(1);
        await expectNoHorizontalOverflow(page);
        await expectAccessible(page);
        await page.screenshot({ path: shot(name, width, scheme), fullPage: width > 390 });
      }
      expect(await page.evaluate(() => (window as unknown as { __extensionMounted?: number }).__extensionMounted)).toBeUndefined();
      expect(errors()).toEqual([]);
    });
  }
}

test('plugins: the admin page mounts under Settings, leaving it runs the cleanup, a refused page is not found', async ({ page }) => {
  const errors = watchConsole(page);
  await stubApi(page, { me: ADMIN });
  await installEditionApi(page, { edition: PLUGIN_EDITION });
  await setView(page, 1440, 'light');
  await page.goto('/settings/edition');
  await page.getByRole('navigation', { name: 'Settings sections' }).getByRole('link', { name: 'Escalation matrix' }).click();
  await expect(page.getByRole('heading', { level: 1, name: 'Escalation matrix' })).toBeVisible();
  await expect(page.getByTestId('extension-host')).toContainText('Who hears about a failed job, and when.');
  await expect(page.getByRole('navigation', { name: 'Settings sections' }).getByRole('link', { name: 'Escalation matrix' })).toHaveAttribute('aria-current', 'page');
  await expectAccessible(page);
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link', { name: 'Shift notes' }).click();
  await expect(page.getByTestId('extension-host')).toContainText('Notes the night shift leaves');
  expect(await page.evaluate(() => (window as unknown as { __extensionCleaned?: number }).__extensionCleaned)).toBe(1);

  await page.goto('/ext/ticket-queue');
  await expect(page.getByRole('heading', { level: 1, name: 'Page not found' })).toBeVisible();
  expect(errors()).toEqual([]);
});

test('plugins: a page script that does not load shows an error with a retry', async ({ page }) => {
  const errors = watchConsole(page, [500], [/Failed to fetch dynamically imported module/]);
  await stubApi(page, { me: ADMIN });
  await installEditionApi(page, { edition: PLUGIN_EDITION });
  await page.route('**/api/v1/ext/shift-notes/page.js', (route) => route.fulfill({ status: 500, body: '' }));
  await setView(page, 1440, 'light');
  await page.goto('/ext/shift-notes');
  const alert = page.getByRole('alert');
  await expect(alert.getByRole('heading', { name: 'This page did not load' })).toBeVisible();
  await expectAccessible(page);
  // The retry asks for a new address (?attempt=1), which this run serves.
  await alert.getByRole('button', { name: 'Try again' }).click();
  await expect(page.getByTestId('extension-host')).toContainText('Notes the night shift leaves');
  expect(errors()).toEqual([]);
});
