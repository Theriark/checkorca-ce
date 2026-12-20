import { expect, test, type Page } from '@playwright/test';

import { HARBOURSIDE, WHITMORE, ORCHARD, SEED_JOBS, installFakeApi, installIngestApi } from './fakeApi';
import { CLEAN_CLIENT_NAME, CLEAN_JOB_NAME, HOSTILE_CLIENT, HOSTILE_CLIENT_ID, HOSTILE_CLIENT_NAME, HOSTILE_FLIP_REASON, HOSTILE_IMG, HOSTILE_JOB_ID, HOSTILE_JOB_NAME, HOSTILE_LINK, hostileJob, installDashboardApi } from './fakeDashboard';
import { ADMIN, SCHEMES, TECHNICIAN, WIDTHS, dataRows, dataTable, expectAccessible, expectNoCutColumns, expectNoHorizontalOverflow, expectNothingRan, setView, shot, stubApi, watchConsole, ROWS } from './helpers';

const HOSTILE_INBOX = `Alerts ${HOSTILE_IMG} box`;

/** The system status with the Veeam inbox and two more under the labels given. */
async function routeSystemStatus(page: Page, labels: readonly [string, string]) {
  await page.route('**/api/v1/system/status', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        worker: { heartbeat_at: new Date(Date.now() - 20_000).toISOString(), age_seconds: 20, stale: false, holder: 'worker-1:42', started_at: '2026-11-19T08:00:00Z' },
        inboxes: [
          { id: 'i1', kind: 'smtp', label: 'Veeam reports', last_message_at: '2026-11-19T23:05:00Z' },
          { id: 'i2', kind: 'webhook', label: labels[0], last_message_at: null },
          { id: 'i3', kind: 'smtp', label: labels[1], last_message_at: null },
        ],
        queue: { pending_messages: 2, pending_notifications: 0, failed_notifications: 0 },
        evaluator_lag_seconds: 0,
        version: '27.0.0',
        revision: '3f9c2a71b0d4e8c5a6f1b2d3e4f5a6b7c8d9e0f1',
        python: '3.14.2',
        extension_api_level: 1,
      }),
    }),
  );
}

for (const scheme of SCHEMES) {
  for (const width of WIDTHS) {
    test(`job detail at ${width} px, ${scheme}: state, 30-day strip, schedule, history, raw message as text`, async ({ page }) => {
      const errors = watchConsole(page);
      await stubApi(page, { me: ADMIN });
      const fake = await installFakeApi(page);
      await installIngestApi(page);
      await installDashboardApi(page, { fake });
      await setView(page, width, scheme);
      await page.goto(`/jobs/${HOSTILE_JOB_ID}`);
      await expect(page.getByRole('heading', { level: 1, name: CLEAN_JOB_NAME })).toBeVisible();
      await expect(page.getByRole('link', { name: CLEAN_CLIENT_NAME })).toBeVisible();
      await expect(page.getByRole('button', { name: 'Acknowledge' })).toBeVisible();
      await expect(page.getByText('Not acknowledged')).toBeVisible();
      // The strip: 30 cells, the last marked as today; icons in the cells.
      const strip = page.getByTestId('day-strip');
      await expect(strip.locator('.co-strip__cell')).toHaveCount(30);
      await expect(strip.locator('.co-strip__cell--today')).toHaveCount(1);
      await expect(strip.locator('.co-strip__cell[data-state="missed"] svg')).toHaveCount(1);
      expect(await strip.locator('.co-strip__cell[data-state="failed"]').count()).toBeGreaterThan(0);
      // Schedule and history.
      await expect(page.getByText('Europe/Lisbon')).toBeVisible();
      // The crumbs are two links with a separator between them.
      await expect(page.locator('.co-pagehead__crumbs')).toHaveText(`All jobs/${CLEAN_CLIENT_NAME}`);
      const runs = dataTable(page, 'Runs');
      await expect(dataRows(runs)).toHaveCount(30);
      await expect(dataRows(runs).first()).toContainText('Missed');
      // An empty note is a dash, never the word None.
      expect(await runs.evaluate((element) => Array.from(element.querySelectorAll('*')).filter((node) => node.textContent === 'None' && !node.closest('.sr-only')).length)).toBe(0);
      expect(await runs.locator('[data-empty]').count()).toBeGreaterThan(0);
      await expectNoCutColumns(page);
      // The history in the viewport, its heading just under the header.
      await page.getByRole('heading', { level: 2, name: 'History' }).evaluate((heading) => {
        window.scrollTo(0, heading.getBoundingClientRect().top + window.scrollY - 80);
      });
      await page.screenshot({ path: shot('job-history', width, scheme) });
      await page.getByRole('tab', { name: /State changes/ }).click();
      await expect(dataRows(dataTable(page, 'State changes'))).toHaveCount(2);
      // The raw message, in the mono face.
      const raw = page.getByTestId('job-raw-message');
      await expect(raw).toContainText(`Job: ${CLEAN_JOB_NAME}`);
      await expect(raw).toContainText('Status: Failed');
      expect(await raw.evaluate((element) => getComputedStyle(element).fontFamily)).toMatch(/JetBrains Mono/);
      await expectNoHorizontalOverflow(page);
      await expectAccessible(page);
      await page.screenshot({ path: shot('job-detail', width, scheme), fullPage: width > 390 });
      expect(errors()).toEqual([]);
    });

    test(`system at ${width} px, ${scheme}: worker, inboxes, queues, build`, async ({ page }) => {
      const errors = watchConsole(page);
      await stubApi(page, { me: ADMIN });
      await routeSystemStatus(page, ['Script results', 'Alerts mailbox']);
      await setView(page, width, scheme);
      await page.goto('/system');
      await expect(page.getByRole('heading', { level: 1, name: 'System' })).toBeVisible();
      await expect(page.getByTestId('worker-state')).toContainText('Ticking');
      await expect(page.getByTestId('evaluator-lag')).toContainText('Up to date');
      await expect(page.getByText('Veeam reports')).toBeVisible();
      await expect(page.getByText('Script results')).toBeVisible();
      await expect(page.getByText('Alerts mailbox')).toBeVisible();
      await expect(page.getByTestId('system-version')).toContainText('27.0.0');
      await expect(page.getByTestId('system-revision')).toContainText('3f9c2a7');
      await expect(page.getByTestId('system-python')).toHaveText('3.14.2');
      await expectNoHorizontalOverflow(page);
      await expectAccessible(page);
      await page.screenshot({ path: shot('system', width, scheme), fullPage: width > 390 });
      if (width === 390) {
        // The phone capture stops at the fold; a second one shows the Build card with the Python line.
        await page.getByRole('heading', { level: 2, name: 'Build' }).evaluate((element) => window.scrollTo(0, element.getBoundingClientRect().top + window.scrollY - 92));
        await expect(page.getByTestId('system-python')).toBeInViewport();
        await page.screenshot({ path: shot('system-build', width, scheme) });
      }
      expect(errors()).toEqual([]);
    });
  }
}

// The same pages with script-carrying names, a raw message with tags and
// inbox labels with tags: all text, nothing runs. Hostile-named captures only.
test('job detail of the hostile job: the name, the client and the raw message stay text, nothing runs', async ({ page }) => {
  const errors = watchConsole(page);
  await stubApi(page, { me: ADMIN });
  const fake = await installFakeApi(page);
  await installIngestApi(page);
  await installDashboardApi(page, { fake, hostile: true });
  await setView(page, 1440, 'light');
  await page.goto(`/jobs/${HOSTILE_JOB_ID}`);
  await expect(page.getByRole('heading', { level: 1, name: HOSTILE_JOB_NAME })).toBeVisible();
  await expect(page.getByRole('link', { name: HOSTILE_CLIENT_NAME })).toBeVisible();
  await page.getByRole('tab', { name: /State changes/ }).click();
  await expect(dataTable(page, 'State changes')).toContainText(HOSTILE_FLIP_REASON);
  // The raw message: literal tags, no element created, nothing ran.
  const raw = page.getByTestId('job-raw-message');
  await expect(raw).toContainText('<script>window.__pwned = 6</script>');
  await expect(raw).toContainText('<a href="javascript:window.__pwned = 8">open</a>');
  expect(await raw.locator('script, img, a').count()).toBe(0);
  await expectNothingRan(page);
  await expectAccessible(page);
  await page.screenshot({ path: 'screenshots/job-detail-hostile-1440-light.png', fullPage: true });
  expect(errors()).toEqual([]);
});

test('system with hostile inbox labels: the labels stay text, nothing runs', async ({ page }) => {
  const errors = watchConsole(page);
  await stubApi(page, { me: ADMIN });
  await routeSystemStatus(page, ['Script <script>window.__pwned = 1</script> results', HOSTILE_INBOX]);
  await setView(page, 1440, 'light');
  await page.goto('/system');
  await expect(page.getByText('Script <script>window.__pwned = 1</script> results')).toBeVisible();
  await expect(page.getByText(HOSTILE_INBOX)).toBeVisible();
  await expectNothingRan(page);
  await expectAccessible(page);
  await page.screenshot({ path: 'screenshots/system-hostile-1440-light.png', fullPage: true });
  expect(errors()).toEqual([]);
});

for (const scheme of SCHEMES) {
  for (const width of WIDTHS) {
    test(`client detail at ${width} px, ${scheme}: the ribbon tab, the history tab and the history export`, async ({ page }) => {
      const errors = watchConsole(page);
      await stubApi(page, { me: ADMIN });
      const fake = await installFakeApi(page);
      const store = await installDashboardApi(page, { fake });
      await setView(page, width, scheme);
      await page.goto(`/clients/${HARBOURSIDE.id}`);
      await expect(page.getByRole('heading', { level: 1, name: HARBOURSIDE.name })).toBeVisible();
      await page.getByRole('tab', { name: 'Night Ribbon' }).click();
      if (width > 390) {
        const ribbon = page.getByTestId('night-ribbon');
        await expect(ribbon.locator('.co-nr__row-svg')).toHaveCount(1);
        await expect(ribbon.locator('.co-nr__ring--hollow')).toHaveCount(1);
        await expect(ribbon.locator('.co-nr__ring--verified')).toHaveCount(2);
      } else {
        await expect(page.getByTestId('ribbon-chips').locator('.co-nrc__chip')).toHaveCount(4);
      }
      await expectAccessible(page);
      await page.screenshot({ path: shot('client-ribbon', width, scheme), fullPage: width > 390 });
      await page.getByRole('tab', { name: 'History' }).click();
      const history = dataTable(page, 'History');
      await expect(history.locator(ROWS)).toHaveCount(1);
      await expect(history).toContainText('SQL dump script');
      await expect(history).toContainText('Finished with warnings');
      const download = page.waitForEvent('download');
      await page.getByRole('button', { name: 'Export history' }).click();
      expect((await download).suggestedFilename()).toBe(`client-${HARBOURSIDE.id}-history.csv`);
      expect(store.calls.some((call) => call.url === `/api/v1/clients/${HARBOURSIDE.id}/export.csv`)).toBe(true);
      await expect(page.locator('.co-toast--success').last()).toContainText('Export downloaded');
      expect(errors()).toEqual([]);
    });
  }
}

test('client detail of the hostile client: name, notes, aliases, jobs, ribbon and history render as text, nothing runs', async ({ page }) => {
  const errors = watchConsole(page);
  await stubApi(page, { me: ADMIN });
  const fake = await installFakeApi(page, { clients: [HARBOURSIDE, WHITMORE, ORCHARD, HOSTILE_CLIENT], jobs: [...SEED_JOBS, hostileJob(null)] });
  await installDashboardApi(page, { fake, hostile: true });
  await setView(page, 1440, 'light');
  await page.goto(`/clients/${HOSTILE_CLIENT_ID}`);
  // The header, the summary (notes with a javascript: link, an alias with an
  // img onerror) and the jobs tab (the job name with an img onerror).
  await expect(page.getByRole('heading', { level: 1, name: HOSTILE_CLIENT_NAME })).toBeVisible();
  await expect(page.getByText(HOSTILE_LINK)).toBeVisible();
  await expect(page.locator('.co-chip', { hasText: HOSTILE_IMG })).toBeVisible();
  await expect(page.getByRole('link', { name: HOSTILE_JOB_NAME })).toBeVisible();
  await expectNothingRan(page);
  await expectAccessible(page);
  // The ribbon tab: the client's one silent run.
  await page.getByRole('tab', { name: 'Night Ribbon' }).click();
  const ribbon = page.getByTestId('night-ribbon');
  await expect(ribbon.locator('.co-nr__row-svg')).toHaveCount(1);
  await expect(ribbon.locator('.co-nr__ring--hollow')).toHaveCount(1);
  await expectNothingRan(page);
  // The history tab: both flips, the job name resolved, the reason with an img onerror.
  await page.getByRole('tab', { name: 'History' }).click();
  const history = dataTable(page, 'History');
  await expect(history.locator(ROWS)).toHaveCount(2);
  await expect(history).toContainText(HOSTILE_JOB_NAME);
  await expect(history).toContainText(HOSTILE_FLIP_REASON);
  await expectNothingRan(page);
  await page.screenshot({ path: 'screenshots/client-hostile-1440-light.png', fullPage: true });
  expect(errors()).toEqual([]);
});

test('jobs list links to the job detail; an unknown job shows the not-found state in the shell', async ({ page }) => {
  await stubApi(page, { me: TECHNICIAN });
  const fake = await installFakeApi(page);
  await installDashboardApi(page, { fake });
  await setView(page, 1440, 'dark');
  await page.goto('/jobs');
  await page.getByRole('link', { name: 'Veeam nightly' }).click();
  await expect(page).toHaveURL(/\/jobs\/j1000000-0000-4000-8000-000000000001$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Veeam nightly' })).toBeVisible();
  await expect(page.getByRole('heading', { level: 3, name: 'No run in the last 30 days' })).toBeVisible();
  await page.goto('/jobs/j1000000-0000-4000-8000-00000000ffff');
  await expect(page.getByRole('heading', { level: 1, name: 'Job not found' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'All jobs' })).toBeVisible();
  await expectAccessible(page);
});
