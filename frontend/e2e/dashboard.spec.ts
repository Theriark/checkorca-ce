import { expect, test } from '@playwright/test';

import { installFakeApi } from './fakeApi';
import { CLEAN_CLIENT_NAME, CLEAN_DIGEST, CLEAN_JOB_NAME, DIGEST, HOSTILE_CLIENT_NAME, HOSTILE_JOB_NAME, HOSTILE_LINK, installDashboardApi } from './fakeDashboard';
import { ADMIN, SCHEMES, TECHNICIAN, WIDTHS, expectAccessible, expectNoContainerOverflow, expectNoHorizontalOverflow, expectNothingRan, setView, shot, stubApi, watchConsole } from './helpers';

// The sandboxed digest frame refuses every script (the hostile digest carries
// some on purpose) and Chromium says so on the console. Nothing else may log.
const SANDBOX_REFUSAL = [/Blocked script execution in 'about:srcdoc'/, /sandboxed and the 'allow-scripts' permission is not set/];

for (const scheme of SCHEMES) {
  for (const width of WIDTHS) {
    test(`morning check at ${width} px, ${scheme}: numbers, ribbon, attention, trend, breakdown, activity`, async ({ page }) => {
      const errors = watchConsole(page);
      await stubApi(page, { me: ADMIN });
      const fake = await installFakeApi(page);
      await installDashboardApi(page, { fake });
      await setView(page, width, scheme);
      await page.goto('/');
      await expect(page.getByRole('heading', { level: 1, name: 'Morning check' })).toBeVisible();
      // Five stat cards with a number, the change and a sparkline; the ring.
      const cards = page.getByTestId('stat-cards').locator('.co-stat');
      await expect(cards).toHaveCount(5);
      await expect(cards.first()).toContainText('9');
      await expect(cards.first()).toContainText('+2 vs yesterday');
      await expect(page.getByTestId('stat-cards').locator('.co-sparkline')).toHaveCount(5);
      await expect(page.getByRole('img', { name: /Coverage: 69 percent, 9 of 13 verified/ })).toBeVisible();
      // The page never says where its data came from.
      await expect(page.getByTestId('seed-label')).toHaveCount(0);
      await expect(page.locator('main')).not.toContainText(/seed data|demo|simulated/i);
      // The ribbon: SVG rows with hollow rings and gap lines above the phone
      // width, status chips at 390 px.
      if (width > 390) {
        const ribbon = page.getByTestId('night-ribbon');
        await expect(ribbon.locator('.co-nr__row-svg')).toHaveCount(3);
        await expect(ribbon.locator('.co-nr__ring--hollow')).toHaveCount(2);
        await expect(ribbon.locator('.co-nr__gap')).toHaveCount(2);
        await expect(ribbon.locator('.co-nr__row-svg .co-nr__morning')).toHaveCount(3);
        // Reduced motion (setView asks for it): the hollow ring does not pulse.
        const animation = await ribbon.locator('.co-nr__ring--hollow').first().evaluate((element) => getComputedStyle(element).animationName);
        expect(animation).toBe('none');
        await expect(page.getByTestId('ribbon-chips')).toHaveCount(0);
        // The drawing never leaves its lane.
        await expectNoContainerOverflow(page, ['.co-nr__lane', '.co-nr__axis']);
        // No hour label prints over the morning label.
        const underMorning = await ribbon.locator('.co-nr__axis-svg').evaluate((svg) => {
          const morning = svg.querySelector('.co-nr__morning-label')?.getBoundingClientRect();
          if (!morning) {
            return -1;
          }
          return Array.from(svg.querySelectorAll('.co-nr__tick-label')).filter((label) => {
            const box = label.getBoundingClientRect();
            return box.right > morning.left && box.left < morning.right;
          }).length;
        });
        expect(underMorning).toBe(0);
      } else {
        const chips = page.getByTestId('ribbon-chips');
        await expect(chips).toBeVisible();
        await expect(chips.locator('.co-nrc__chip')).toHaveCount(8);
        await expect(chips.locator('.co-nrc__chip[data-state="missed"] .co-badge svg')).toHaveCount(1);
        await expect(page.getByTestId('night-ribbon')).toHaveCount(0);
      }
      // Needs attention: silent first, then failed, then warning; names are text.
      const attention = page.getByRole('list', { name: 'Needs attention' });
      const rows = attention.getByRole('listitem');
      await expect(rows).toHaveCount(4);
      await expect(rows.nth(0)).toHaveAttribute('data-state', 'missed');
      await expect(rows.nth(1)).toHaveAttribute('data-state', 'overdue');
      await expect(rows.nth(2)).toHaveAttribute('data-state', 'failed');
      await expect(rows.nth(3)).toHaveAttribute('data-state', 'warning');
      await expect(rows.nth(0)).toContainText(CLEAN_JOB_NAME);
      await expect(rows.nth(0)).toContainText(CLEAN_CLIENT_NAME);
      await expect(rows.nth(2)).toContainText('Acknowledged');
      await expect(rows.nth(2).getByRole('link', { name: 'Open message' })).toBeVisible();
      // The buttons never squeeze the job and client names (66 px at 768 once).
      const bodyWidths = await attention.locator('.co-attn__body').evaluateAll((items) => items.map((item) => item.getBoundingClientRect().width));
      expect(Math.min(...bodyWidths)).toBeGreaterThan(160);
      // The change arrows keep their 14 px (one shrank to a dot at 1440 once).
      const arrows = await page.getByTestId('stat-cards').locator('.co-stat__change svg').evaluateAll((items) => items.map((item) => Math.round(item.getBoundingClientRect().width)));
      expect(arrows.length).toBeGreaterThan(0);
      expect(arrows.every((arrow) => arrow === 14)).toBe(true);
      // Trend, breakdown and activity.
      await expect(page.getByRole('img', { name: /Last 30 days: 30 days/ })).toBeVisible();
      await expect(page.getByRole('list', { name: /Breakdown/ }).locator('.co-bd__row')).toHaveCount(3);
      const activity = page.getByRole('list', { name: 'Activity' });
      await expect(activity.getByRole('listitem')).toHaveCount(3);
      await expect(activity).toContainText(`${CLEAN_JOB_NAME} (${CLEAN_CLIENT_NAME}): ok to missed`);
      await expectNoHorizontalOverflow(page);
      await expectNoContainerOverflow(page, ['.co-stat', '.co-ring', '.co-dash__card']);
      await expectAccessible(page);
      await page.screenshot({ path: shot('morning-check', width, scheme), fullPage: width > 390 });
      await page.getByRole('group', { name: 'Group by' }).getByRole('button', { name: 'Client', exact: true }).click();
      const byClient = page.getByRole('list', { name: 'Breakdown: Client' });
      await expect(byClient.locator('.co-bd__row')).toHaveCount(3);
      await expect(byClient).toContainText(CLEAN_CLIENT_NAME);
      expect(errors()).toEqual([]);
    });
  }
}

// The hostile names (script tag, img onerror, javascript: link) in the
// attention list, the ribbon, the activity and the breakdown: all text,
// nothing runs. Screenshots of this data say hostile in their name.
for (const width of [1440, 390]) {
  test(`morning check with hostile names at ${width} px: every one renders as text, nothing runs`, async ({ page }) => {
    const errors = watchConsole(page);
    await stubApi(page, { me: ADMIN });
    const fake = await installFakeApi(page);
    await installDashboardApi(page, { fake, hostile: true });
    await setView(page, width, 'light');
    await page.goto('/');
    const rows = page.getByRole('list', { name: 'Needs attention' }).getByRole('listitem');
    await expect(rows).toHaveCount(4);
    await expect(rows.nth(0)).toContainText(HOSTILE_JOB_NAME);
    await expect(rows.nth(0)).toContainText(HOSTILE_CLIENT_NAME);
    const activity = page.getByRole('list', { name: 'Activity' });
    await expect(activity).toContainText(HOSTILE_JOB_NAME);
    await expect(activity).toContainText(HOSTILE_CLIENT_NAME);
    await expect(activity).toContainText(HOSTILE_LINK);
    await expectNothingRan(page);
    await expectNoHorizontalOverflow(page);
    await page.screenshot({ path: `screenshots/morning-check-hostile-${width}-light.png`, fullPage: width > 390 });
    await page.getByRole('group', { name: 'Group by' }).getByRole('button', { name: 'Client', exact: true }).click();
    await expect(page.getByRole('list', { name: 'Breakdown: Client' })).toContainText(HOSTILE_CLIENT_NAME);
    await expectNothingRan(page);
    expect(errors()).toEqual([]);
  });
}

test('morning check: problems only narrows the ribbon, acknowledge posts and shows the time, the day export downloads', async ({ page }) => {
  const errors = watchConsole(page);
  await stubApi(page, { me: ADMIN });
  const fake = await installFakeApi(page);
  const store = await installDashboardApi(page, { fake });
  await setView(page, 1440, 'light');
  await page.goto('/');
  const ribbon = page.getByTestId('night-ribbon');
  await expect(ribbon.locator('.co-nr__row-svg')).toHaveCount(3);
  await page.getByRole('switch', { name: 'Problems only' }).check();
  await expect.poll(() => store.calls.some((call) => call.url.includes('/dashboard/ribbon') && call.url.includes('problems_only=true'))).toBe(true);
  // The verified-only job (Veeam nightly) is gone; every silent job stays.
  await expect(ribbon.locator('.co-nr__ring--verified')).toHaveCount(2);
  await expect(ribbon.locator('.co-nr__ring--hollow')).toHaveCount(2);
  await page.getByRole('switch', { name: 'Problems only' }).uncheck();
  await expect(ribbon.locator('.co-nr__ring--verified')).toHaveCount(3);

  // Acknowledge the silent job: the API answers the time, the row shows it.
  const first = page.getByRole('list', { name: 'Needs attention' }).getByRole('listitem').first();
  await first.getByRole('button', { name: 'Acknowledge' }).click();
  await expect(page.locator('.co-toast--success')).toContainText('Acknowledged');
  await expect(first).toContainText('Acknowledged');
  await expect(first.getByRole('button', { name: 'Acknowledge' })).toHaveCount(0);
  const post = store.calls.find((call) => call.method === 'POST' && call.url.endsWith('/acknowledge'));
  expect(post?.url).toContain(`/jobs/`);
  await expectAccessible(page);
  await page.screenshot({ path: 'screenshots/morning-check-acknowledged-1440-light.png' });

  // Pause from the list opens the shared dialog with the job name.
  await first.getByRole('button', { name: 'Pause' }).click();
  await expect(page.getByRole('dialog', { name: new RegExp(`Pause .*copy`) })).toBeVisible();
  await page.keyboard.press('Escape');

  // The day export is a CSV download named after the day.
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export today (CSV)' }).click();
  const file = await download;
  expect(file.suggestedFilename()).toMatch(/^day-\d{4}-\d{2}-\d{2}\.csv$/);
  await expect(page.locator('.co-toast--success').last()).toContainText('Export downloaded');
  // No date: the server picks today in the digest zone; the name is the day of the rows.
  const dayCall = store.calls.find((call) => call.url.includes('/exports/day.csv'));
  expect(dayCall?.url).toBeDefined();
  expect(dayCall?.url).not.toContain('date=');
  const history = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export last 30 days (CSV)' }).click();
  expect((await history).suggestedFilename()).toMatch(/^history-\d{4}-\d{2}-\d{2}\.csv$/);
  expect(errors()).toEqual([]);
});

for (const scheme of SCHEMES) {
  for (const width of WIDTHS) {
    test(`digest preview at ${width} px, ${scheme}: the e-mail in a sandboxed frame, the subject and the text tab`, async ({ page }) => {
      const errors = watchConsole(page, [], SANDBOX_REFUSAL);
      await stubApi(page, { me: ADMIN });
      const fake = await installFakeApi(page);
      const store = await installDashboardApi(page, { fake });
      await setView(page, width, scheme);
      await page.goto('/');
      await page.getByRole('button', { name: 'Preview the digest' }).click();
      const dialog = page.getByRole('dialog', { name: 'Morning digest' });
      await expect(dialog).toBeVisible();
      await expect(dialog).toContainText('1 failed, 2 silent, 1 warning, 9 verified');
      // The first request names no day: the server answers today in its zone.
      const firstPreview = store.calls.find((call) => call.url.includes('/digest/preview'));
      expect(firstPreview?.url).toBeDefined();
      expect(firstPreview?.url).not.toContain('date=');
      await expect(dialog.locator('.co-digest__subject-text')).toHaveText(CLEAN_DIGEST.subject);
      // The Day field names the weekday and the month: never 12/20/2026.
      await expect(dialog.getByRole('combobox', { name: 'Day' })).toHaveText(/^[A-Z][a-z]{2} \d{1,2} [A-Z][a-z]{2} \d{4}$/);
      const frame = dialog.getByTestId('digest-frame');
      await expect(frame).toHaveAttribute('sandbox', '');
      const inner = page.frameLocator('[data-testid="digest-frame"]');
      await expect(inner.locator('body')).toContainText('Morning check');
      await expect(inner.locator('table')).toContainText(CLEAN_JOB_NAME);
      await expectAccessible(page, { frames: false });
      await page.screenshot({ path: shot('digest-preview', width, scheme) });
      await dialog.getByRole('tab', { name: 'As text' }).click();
      await expect(dialog.getByTestId('digest-text')).toContainText(`${CLEAN_JOB_NAME} (${CLEAN_CLIENT_NAME}): missed`);
      expect(errors()).toEqual([]);
    });
  }
}

for (const scheme of SCHEMES) {
  for (const width of WIDTHS) {
    test(`morning check with a long needs-attention list at ${width} px, ${scheme}: the top 10, Show all and the trend beside it`, async ({ page }) => {
      const errors = watchConsole(page);
      await stubApi(page, { me: ADMIN });
      const fake = await installFakeApi(page);
      await installDashboardApi(page, { fake, extraAttention: 54 });
      await setView(page, width, scheme);
      await page.goto('/');
      const list = page.getByRole('list', { name: 'Needs attention' });
      await expect(list.locator(':scope > li')).toHaveCount(10);
      await expect(page.getByText('58 jobs')).toBeVisible();
      const more = page.getByRole('button', { name: 'Show all 58' });
      await expect(more).toHaveAttribute('aria-expanded', 'false');
      // The 30-day card stays beside the list, its top level with the list's.
      if (width === 1440) {
        const listBox = await page.locator('section[aria-labelledby="attention-title"]').boundingBox();
        const trendBox = await page.locator('section[aria-labelledby="trend-title"]').boundingBox();
        expect(Math.abs((listBox?.y ?? 0) - (trendBox?.y ?? 1000))).toBeLessThan(2);
        expect(trendBox?.x ?? 0).toBeGreaterThan(listBox?.x ?? 0);
        // Ten rows keep the page short: no long single column of cards.
        expect(listBox?.height ?? 0).toBeLessThan(1400);
      }
      await expectNoHorizontalOverflow(page);
      await expectAccessible(page);
      // A phone captures the viewport: bring the list into it. Wider widths
      // capture the full page from the top.
      if (width === 390) {
        await page.locator('section[aria-labelledby="attention-title"]').scrollIntoViewIfNeeded();
      }
      await page.screenshot({ path: shot('morning-check-attention', width, scheme), fullPage: width > 390 });
      await more.click();
      await expect(list.locator(':scope > li')).toHaveCount(58);
      await expect(page.getByRole('button', { name: 'Show the top 10' })).toHaveAttribute('aria-expanded', 'true');
      await page.getByRole('button', { name: 'Show the top 10' }).click();
      await expect(list.locator(':scope > li')).toHaveCount(10);
      expect(errors()).toEqual([]);
    });
  }
}

test('digest preview with a hostile digest: a sandboxed frame without script permission renders the e-mail, the subject and the text tab escape', async ({ page }) => {
  const errors = watchConsole(page, [], SANDBOX_REFUSAL);
  await stubApi(page, { me: ADMIN });
  const fake = await installFakeApi(page);
  await installDashboardApi(page, { fake, hostile: true });
  await setView(page, 1440, 'light');
  await page.goto('/');
  await page.getByRole('button', { name: 'Preview the digest' }).click();
  const dialog = page.getByRole('dialog', { name: 'Morning digest' });
  await expect(dialog).toBeVisible();
  // The subject carries a script tag and an img onerror: shown as text.
  await expect(dialog.locator('.co-digest__subject-text')).toHaveText(DIGEST.subject);
  expect(await dialog.locator('script, [onerror], a[href^="javascript:"]').count()).toBe(0);
  const frame = dialog.getByTestId('digest-frame');
  // An empty sandbox: no allow-scripts, no allow-same-origin, nothing else.
  await expect(frame).toHaveAttribute('sandbox', '');
  await expect(frame).not.toHaveAttribute('src', /./);
  const inner = page.frameLocator('[data-testid="digest-frame"]');
  await expect(inner.locator('body')).toContainText('Morning check');
  await expect(inner.locator('body')).toContainText(HOSTILE_JOB_NAME);
  // The fixture's script, onerror and javascript: link would replace the
  // whole body with the word pwned (the job name itself contains it as
  // text), so the table must stay, even after the link is clicked.
  await expect(inner.locator('table')).toHaveCount(1);
  await inner.getByRole('link', { name: 'Open the dashboard' }).click();
  await expect(inner.locator('table')).toHaveCount(1);
  await expect(inner.locator('body')).toContainText('9 verified, 1 failed, 2 silent, 1 warning.');
  await expectNothingRan(page);
  // The frame runs no script, so axe checks the dialog and the frame element only.
  await expectAccessible(page, { frames: false });
  await page.screenshot({ path: 'screenshots/digest-preview-hostile-1440-light.png' });
  await dialog.getByRole('tab', { name: 'As text' }).click();
  await expect(dialog.getByTestId('digest-text')).toContainText('<script>alert(1)</script>');
  expect(await dialog.locator('script').count()).toBe(0);
  expect(errors()).toEqual([]);
});

test('morning check: the first-run checklist, then the error state with a retry', async ({ page }) => {
  const errors = watchConsole(page, [503]);
  await stubApi(page, { me: ADMIN });
  await installFakeApi(page, { clients: [], jobs: [] });
  await installDashboardApi(page, { empty: true });
  await setView(page, 1440, 'light');
  await page.goto('/');
  await expect(page.getByRole('heading', { level: 3, name: 'Your morning check starts here' })).toBeVisible();
  await expect(page.locator('.co-empty__steps li')).toHaveCount(4);
  await expect(page.getByRole('link', { name: 'Create the first client' })).toBeVisible();
  await expectAccessible(page);
  await page.screenshot({ path: 'screenshots/morning-check-empty-1440-light.png', fullPage: true });

  await page.unroute('**/api/v1/dashboard/today');
  await page.route('**/api/v1/dashboard/today', (route) =>
    route.fulfill({ status: 503, headers: { 'content-type': 'application/problem+json' }, body: JSON.stringify({ title: 'Service Unavailable', status: 503, detail: 'The database did not answer in time.', request_id: 'req-7c41d2-503' }) }),
  );
  await page.reload();
  await expect(page.getByRole('alert').first()).toContainText('The database did not answer in time.');
  await expect(page.getByRole('alert').first()).toContainText('req-7c41d2-503');
  await expect(page.getByRole('button', { name: 'Try again' }).first()).toBeVisible();
  await expectAccessible(page);
  await page.screenshot({ path: 'screenshots/morning-check-error-1440-light.png' });
  expect(errors()).toEqual([]);
});

test('morning check: the technician has the same page, at tablet width in dark', async ({ page }) => {
  const errors = watchConsole(page);
  await stubApi(page, { me: TECHNICIAN });
  const fake = await installFakeApi(page);
  await installDashboardApi(page, { fake });
  await setView(page, 768, 'dark');
  await page.goto('/');
  await expect(page.getByTestId('night-ribbon').locator('.co-nr__ring--hollow')).toHaveCount(2);
  await expect(page.getByRole('list', { name: 'Needs attention' }).getByRole('button', { name: 'Acknowledge' }).first()).toBeVisible();
  await expect(page.getByRole('button', { name: 'Export today (CSV)' })).toBeVisible();
  await expectAccessible(page);
  expect(errors()).toEqual([]);
});
