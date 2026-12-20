import { expect, test, type Page } from '@playwright/test';

import { HALDEN_PACK, installFakeApi, installIngestApi, installParserApi, packYaml } from './fakeApi';
import { ADMIN, SCHEMES, TECHNICIAN, WIDTHS, expectAccessible, expectNoHorizontalOverflow, setView, shot, stubApi, watchConsole, ROWS, dataTable } from './helpers';

const SAMPLE = [
  'From: Backup Server <backup@example.com>',
  'To: alerts@example.com',
  'Subject: Nightly file backup failed',
  'Date: Fri, 20 Nov 2026 02:14:00 +0000',
  'Message-ID: <20261120021400.fs01@example.com>',
  '',
  'Job: Nightly file backup',
  'Client: Blue Fern Studio',
  'Status: Failed',
  'Error: disk quota exceeded on target',
  '',
].join('\r\n');
/** The same mail with a script tag in the body: it must stay text. */
const HOSTILE_SAMPLE = `${SAMPLE}<script>window.__pwned = 1</script>\r\n`;

async function installAll(page: Page) {
  const fake = await installFakeApi(page);
  const ingest = await installIngestApi(page);
  const parsers = await installParserApi(page, { fake, ingest });
  return { fake, ingest, parsers };
}

/** Replace the whole document of the CodeMirror editor: select all, then
 *  paste the text (CodeMirror reads the clipboard data of the paste event). */
async function replaceYaml(page: Page, yaml: string) {
  const content = page.locator('.cm-content');
  await content.click();
  await page.keyboard.press('ControlOrMeta+a');
  await content.evaluate((element, text) => {
    const data = new DataTransfer();
    data.setData('text/plain', text);
    element.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }));
  }, yaml);
  await expect(content).toContainText(yaml.split('\n')[0] ?? '');
}

for (const scheme of SCHEMES) {
  for (const width of WIDTHS) {
    test(`parsers list and a built-in pack at ${width} px, ${scheme}: badges with icon and word, the enabled switch, the bundled read-only editor`, async ({ page }) => {
      const errors = watchConsole(page);
      await stubApi(page, { me: ADMIN });
      const { parsers } = await installAll(page);
      await setView(page, width, scheme);
      await page.goto('/parsers');
      await expect(page.getByRole('heading', { level: 1, name: 'Parsers' })).toBeVisible();
      const table = dataTable(page, 'Parser packs with their vendor, version, source and status');
      await expect(table.locator(ROWS)).toHaveCount(2);
      await expect(page.getByText('2 packs')).toBeVisible();
      const generic = table.locator(ROWS).filter({ hasText: 'generic-keywords' });
      await expect(generic).toContainText('Generic');
      await expect(generic).toContainText('Built-in');
      await expect(generic).toContainText('Unverified');
      await expect(generic).not.toContainText(/synthetic/i);
      await expect(generic.locator('.co-badge svg')).toHaveCount(1);
      await expect(generic.getByRole('switch', { name: 'Enabled: generic-keywords' })).toBeChecked();
      const halden = table.locator(ROWS).filter({ hasText: 'halden-backup' });
      await expect(halden).toContainText('Custom');
      await expect(halden.getByRole('switch', { name: 'Enabled: halden-backup' })).not.toBeChecked();
      await expectNoHorizontalOverflow(page);
      await expectAccessible(page);
      await page.screenshot({ path: shot('parsers', width, scheme), fullPage: width > 390 });
      // The switch enables the pack from the worker's next tick.
      await halden.getByRole('switch', { name: 'Enabled: halden-backup' }).click();
      await expect(page.locator('.co-toast--success').last()).toContainText('Pack enabled');
      await expect(page.locator('.co-toast--success').last()).toContainText('next tick');
      expect(parsers.calls.some((call) => call.method === 'POST' && call.url.endsWith('/halden-backup/enable'))).toBe(true);
      await expect(halden.getByRole('switch', { name: 'Enabled: halden-backup' })).toBeChecked();

      // The built-in pack: read-only, the editor bundled (no CDN script).
      await generic.getByRole('link', { name: 'generic-keywords' }).click();
      await expect(page.getByRole('heading', { level: 1, name: 'generic-keywords' })).toBeVisible();
      await expect(page.getByText('Read-only', { exact: true })).toBeVisible();
      await expect(page.getByText('Built-in packs are read-only.', { exact: false })).toBeVisible();
      const content = page.locator('.cm-content');
      await expect(content).toHaveAttribute('contenteditable', 'false');
      await expect(content).toHaveAttribute('aria-label', 'Pack YAML editor');
      await expect(content).toContainText('id: generic-keywords');
      await expect(page.locator('.cm-gutters')).toBeVisible();
      // A comment on the active line reads at 4.5:1 or more (axe below runs
      // color-contrast on it): put the cursor on a comment line.
      await page.locator('.cm-line').filter({ has: page.locator('.tok-comment') }).first().click();
      await expect(page.locator('.cm-activeLine .tok-comment').first()).toBeVisible();
      expect(await page.locator('script[src]').evaluateAll((nodes) => nodes.map((node) => (node as HTMLScriptElement).src).filter((src) => !src.startsWith(location.origin)))).toEqual([]);
      await expect(page.getByRole('button', { name: 'Save pack' })).toHaveCount(0);
      await expect(page.getByRole('switch', { name: 'Enabled' })).toBeChecked();
      await expect(page.getByRole('button', { name: 'Export YAML' })).toBeVisible();
      await expect(page.getByLabel('Mail', { exact: true })).toBeVisible();
      await expectNoHorizontalOverflow(page);
      await expectAccessible(page);
      // The 'Pack enabled' toast of the list stays up; dismiss it first.
      const toasts = page.locator('.co-toast');
      for (const toast of await toasts.all()) {
        await toast.getByRole('button', { name: 'Dismiss' }).click();
      }
      await expect(toasts).toHaveCount(0);
      await page.screenshot({ path: shot('pack-detail', width, scheme), fullPage: width > 390 });
      expect(errors()).toEqual([]);
    });
  }
}

for (const [width, scheme] of [
  [1440, 'light'],
  [390, 'dark'],
] as const) {
  test(`parsers: a custom pack is edited in place; the bench runs the edited YAML; a 422 lands at its line; the save succeeds after the fix (${width} px, ${scheme})`, async ({ page }) => {
    // The 422 of the first save is expected.
    const errors = watchConsole(page, [422]);
    await stubApi(page, { me: ADMIN });
    const { parsers } = await installAll(page);
    await setView(page, width, scheme);
    await page.goto(`/parsers/packs/${HALDEN_PACK.id}`);
    await expect(page.getByRole('heading', { level: 1, name: HALDEN_PACK.id })).toBeVisible();
    const content = page.locator('.cm-content');
    await expect(content).toHaveAttribute('contenteditable', 'true');
    await expect(page.getByRole('button', { name: 'Save pack' })).toBeDisabled();
    await expect(page.getByText(/\d+ lines/)).toBeVisible();
    // An edit that adds a rule, still at the stored version: Save is live; the
    // bench says it runs the edited YAML and claims the mail with it.
    await replaceYaml(page, packYaml(HALDEN_PACK.id, 1, 'Halden Backup', "  - {status: warning, regex: '(?i)\\bwarn'}"));
    await expect(content).toContainText('status: warning');
    await expect(page.getByText('Unsaved changes')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Save pack' })).toBeEnabled();
    await expect(page.getByText('The bench runs the YAML in the editor in place of the stored pack, so you can try it before saving.')).toBeVisible();
    await page.getByRole('button', { name: 'Load a failure report' }).click();
    await page.getByRole('button', { name: 'Run the packs' }).click();
    const answer = page.getByRole('region', { name: 'What the packs made of it' });
    await expect(answer).toBeVisible();
    await expect(answer.locator('.co-bench__claimant')).toHaveText(HALDEN_PACK.id);
    await expect(answer.getByRole('table', { name: 'Scores' }).locator(ROWS).filter({ hasText: HALDEN_PACK.id })).toContainText('edited');
    const benchCall = parsers.calls.find((call) => call.method === 'POST' && call.url.endsWith('/packs/test'));
    expect(benchCall?.body).toContain('"pack":"id: halden-backup');
    await expectAccessible(page);
    // Running the bench scrolled the page. Above the phone width a full-page
    // capture starts from the top; at 390 px (fixed bottom bar) a viewport
    // capture shows the bench's answer, as the other phone captures do.
    if (width > 390) {
      await page.evaluate(() => window.scrollTo(0, 0));
    } else {
      // The answer's top just under the sticky header.
      await answer.evaluate((element) => window.scrollTo(0, element.getBoundingClientRect().top + window.scrollY - 76));
    }
    await page.screenshot({ path: shot('pack-bench-edited', width, scheme), fullPage: width > 390 });
    // A rule that does not compile: the engine loads the edited pack before
    // the run, so the bench answers 422 with the issue at its path; it is
    // shown in the bench, not as an error page.
    await replaceYaml(page, packYaml(HALDEN_PACK.id, 1, 'Halden Backup', "  - {status: warning, regex: '('}"));
    await expect(content).toContainText("regex: '('");
    await page.getByRole('button', { name: 'Run the packs' }).click();
    const benchIssue = page.locator('.co-bench__form').getByRole('alert');
    await expect(benchIssue).toContainText('status_rules › 0 › regex');
    await expect(benchIssue).toContainText('missing )');
    // The save: two issues, each at its path and line, marked in the editor.
    await page.getByRole('button', { name: 'Save pack' }).click();
    const issues = page.getByRole('alert').filter({ hasText: 'The pack does not load' });
    await expect(issues).toBeVisible();
    await expect(issues).toContainText('At version');
    await expect(issues).toContainText('line 2');
    await expect(issues).toContainText('must be higher than 1.');
    await expect(issues).toContainText('At status_rules › 0 › regex');
    await expect(issues).toContainText('line 16');
    await expect(issues).toContainText('is not a valid pattern: missing ).');
    await expect(page.locator('.cm-lint-marker-error')).toHaveCount(2);
    await expectNoHorizontalOverflow(page);
    await expectAccessible(page);
    await page.screenshot({ path: shot('pack-editor-issues', width, scheme), fullPage: true });
    // The fix saves and the issues go.
    await replaceYaml(page, packYaml(HALDEN_PACK.id, 2, 'Halden Backup'));
    await expect(content).toContainText('version: 2');
    await page.getByRole('button', { name: 'Save pack' }).click();
    await expect(page.locator('.co-toast--success').last()).toContainText('Pack saved');
    await expect(issues).toHaveCount(0);
    await expect(page.locator('.cm-lint-marker-error')).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Save pack' })).toBeDisabled();
    await expect(page.getByText('Unsaved changes')).toHaveCount(0);
    expect(parsers.packs.find((item) => item.id === HALDEN_PACK.id)?.version).toBe(2);
    await expect(page.locator('.co-kv').filter({ hasText: 'Version' })).toContainText('2');
    // Discard restores the stored text.
    await replaceYaml(page, 'id: halden-backup\nversion: 3\n');
    await expect(page.getByText('Unsaved changes')).toBeVisible();
    await page.getByRole('button', { name: 'Discard changes' }).click();
    await expect(content).toContainText("vendor: Halden Backup");
    await expect(page.getByRole('button', { name: 'Save pack' })).toBeDisabled();
    expect(errors()).toEqual([]);
  });
}

/** Press Tab until the element has the focus, or give up after a bounded
 *  number of stops; answers the number of stops it took. */
async function tabUntilFocused(page: Page, selector: string, maxStops = 40): Promise<number> {
  for (let stops = 1; stops <= maxStops; stops += 1) {
    await page.keyboard.press('Tab');
    if (await page.evaluate((target) => document.activeElement?.matches(target) ?? false, selector)) {
      return stops;
    }
  }
  throw new Error(`${selector} was not reached in ${maxStops} tab stops`);
}

for (const [width, scheme] of [
  [1440, 'light'],
  [390, 'dark'],
] as const) {
  test(`parsers: the keyboard reaches the YAML editor (Tab indents, Escape then Tab leaves) and the mail as read in the bench (${width} px, ${scheme})`, async ({ page }) => {
    const errors = watchConsole(page);
    await stubApi(page, { me: ADMIN });
    await installAll(page);
    await setView(page, width, scheme);
    await page.goto(`/parsers/packs/${HALDEN_PACK.id}`);
    await expect(page.getByRole('heading', { level: 1, name: HALDEN_PACK.id })).toBeVisible();
    const content = page.locator('.cm-content');
    await expect(content).toHaveAttribute('contenteditable', 'true');
    // Tab from the top of the page lands in the editor; the stop is marked.
    await tabUntilFocused(page, '.cm-content');
    await expect(content).toBeFocused();
    await expect(page.locator('.cm-editor.cm-focused')).toHaveCount(1);
    // Tab inside the editor indents the line, so the focus stays put.
    await page.keyboard.press('Tab');
    await expect(content).toBeFocused();
    await expect(content.locator('.cm-line').first()).toHaveText(/^\s+id: halden-backup/);
    await expect(page.getByText('Unsaved changes')).toBeVisible();
    // Escape, then Tab leaves the editor for the next stop.
    await page.keyboard.press('Escape');
    await page.keyboard.press('Tab');
    await expect(content).not.toBeFocused();
    expect(await page.evaluate(() => Boolean(document.activeElement?.closest('.cm-editor')))).toBe(false);
    // Shift+Tab goes back in.
    await page.keyboard.press('Shift+Tab');
    await expect(content).toBeFocused();
    await page.getByRole('button', { name: 'Discard changes' }).click();
    await expect(page.getByText('Unsaved changes')).toHaveCount(0);
    // The bench: the mail as read is a tab stop with a visible outline.
    await page.goto('/parsers/bench');
    await expect(page.getByRole('heading', { level: 1, name: 'Test bench' })).toBeVisible();
    await page.getByRole('button', { name: 'Load a failure report' }).click();
    await page.getByRole('button', { name: 'Run the packs' }).click();
    const raw = page.locator('.co-raw--bench');
    await expect(raw).toBeVisible();
    await page.getByRole('button', { name: 'Run the packs' }).focus();
    await tabUntilFocused(page, '.co-raw--bench');
    await expect(raw).toBeFocused();
    const outline = await raw.evaluate((element) => {
      const style = getComputedStyle(element);
      return { style: style.outlineStyle, width: style.outlineWidth };
    });
    // The ring is the 2 px author style, never the browser's auto ring; the
    // width is read as at least 2 px because Chromium once reported the
    // medium 3 px for the same rule at 390 px dark under load.
    expect(outline.style).toBe('solid');
    expect(parseFloat(outline.width)).toBeGreaterThanOrEqual(2);
    await expectAccessible(page);
    expect(errors()).toEqual([]);
  });
}

for (const scheme of SCHEMES) {
  for (const width of WIDTHS) {
    test(`parsers: the test bench waits out a busy bench (503) and highlights the spans in the mail as read; a script tag stays text (${width} px, ${scheme})`, async ({ page }) => {
      // The 503 of the busy bench is expected.
      const errors = watchConsole(page, [503]);
      await stubApi(page, { me: ADMIN });
      const { parsers } = await installAll(page);
      await setView(page, width, scheme);
      await page.goto('/parsers/bench');
      await expect(page.getByRole('heading', { level: 1, name: 'Test bench' })).toBeVisible();
      await expect(page.getByText('Run the packs to see the answer here.')).toBeVisible();
      await page.getByRole('button', { name: 'Run the packs' }).click();
      await expect(page.getByText('Paste or upload a mail first.')).toBeVisible();
      await page.getByLabel('Mail', { exact: true }).fill(SAMPLE);
      parsers.busyRuns = 1;
      await page.getByRole('button', { name: 'Run the packs' }).click();
      // Busy: a note with the wait and a button, never an error page; then the retry answers.
      const busy = page.getByRole('status').filter({ hasText: 'The bench is busy' });
      await expect(busy).toBeVisible();
      // The wait counts down from the Retry-After of 3 s; under load the first
      // paint may already show 2 or 1.
      await expect(busy).toContainText(/Trying again in [1-3] s\./);
      await expect(busy.getByRole('button', { name: 'Try again now' })).toBeVisible();
      await expect(page.getByRole('alert')).toHaveCount(0);
      await page.screenshot({ path: shot('bench-busy', width, scheme) });
      const answer = page.getByRole('region', { name: 'What the packs made of it' });
      await expect(answer).toBeVisible({ timeout: 10_000 });
      await expect(busy).toHaveCount(0);
      expect(parsers.calls.filter((call) => call.method === 'POST' && call.url.endsWith('/packs/test'))).toHaveLength(2);
      await expect(answer.locator('.co-bench__claimant')).toHaveText('generic-keywords');
      await expect(answer).toContainText('Parsed');
      const scores = answer.getByRole('table', { name: 'Scores' });
      await expect(scores.locator(ROWS)).toHaveCount(1);
      await expect(answer).toContainText('Result 1');
      await expect(answer).toContainText('disk quota exceeded on target');
      const body = page.getByTestId('bench-body');
      await expect(body.locator('mark[data-field="job_name"]')).toContainText('Nightly file backup');
      await expect(body.locator('mark[data-field="client_hint"]')).toContainText('Blue Fern Studio');
      await expect(body.locator('mark[data-field="status"]')).toContainText('Failed');
      await expect(body.locator('mark[data-field="details.error"]')).toContainText('disk quota exceeded on target');
      await expectNoHorizontalOverflow(page);
      await expectAccessible(page);
      // Above the phone width the whole page from the top; at 390 px (fixed
      // bottom bar) a viewport capture with the answer under the sticky header.
      if (width > 390) {
        await page.evaluate(() => window.scrollTo(0, 0));
      } else {
        await answer.evaluate((element) => window.scrollTo(0, element.getBoundingClientRect().top + window.scrollY - 76));
      }
      await page.screenshot({ path: shot('bench', width, scheme), fullPage: width > 390 });
      // A script tag in the mail stays text (no screenshot of this one).
      await page.getByLabel('Mail', { exact: true }).fill(HOSTILE_SAMPLE);
      await page.getByRole('button', { name: 'Run the packs' }).click();
      await expect(body).toContainText('<script>window.__pwned = 1</script>');
      expect(await body.locator('script').count()).toBe(0);
      expect(await page.evaluate(() => (window as unknown as { __pwned?: number }).__pwned)).toBeUndefined();
      // A mail no pack claims.
      await page.getByLabel('Mail', { exact: true }).fill('From: a@example.com\r\nSubject: Lunch menu\r\n\r\nSoup of the day.\r\n');
      await page.getByRole('button', { name: 'Run the packs' }).click();
      await expect(answer).toContainText('No pack claims this mail');
      await expect(answer).toContainText('Unmatched');
      await expect(answer).toContainText('No result.');
      expect(errors()).toEqual([]);
    });
  }
}

test('parsers: import refuses a pack with issues, by path, and opens a good one', async ({ page }) => {
  const errors = watchConsole(page, [422]);
  await stubApi(page, { me: ADMIN });
  await installAll(page);
  await setView(page, 1440, 'dark');
  await page.goto('/parsers');
  await page.getByRole('button', { name: 'Import pack' }).first().click();
  const dialog = page.getByRole('dialog', { name: 'Import a parser pack' });
  await dialog.getByRole('button', { name: 'Import', exact: true }).click();
  await expect(dialog.getByText('Choose a file first.')).toBeVisible();
  await dialog.getByLabel('Pack YAML file').setInputFiles({ name: 'bad.yaml', mimeType: 'application/yaml', buffer: Buffer.from(packYaml('Bad Id', 0, 'Nobody')) });
  await dialog.getByRole('button', { name: 'Import', exact: true }).click();
  await expect(dialog.getByRole('alert')).toContainText('The pack was not imported');
  await expect(dialog.getByRole('alert')).toContainText('id: is not a pack id');
  await expect(dialog.getByRole('alert')).toContainText('version: must be a whole number from 1.');
  await expectAccessible(page);
  await page.screenshot({ path: 'screenshots/pack-import-issues-1440-dark.png' });
  await dialog.getByLabel('Pack YAML file').setInputFiles({ name: 'cove-mail.yaml', mimeType: 'application/yaml', buffer: Buffer.from(packYaml('cove-mail', 1, 'Cove')) });
  await dialog.getByRole('button', { name: 'Import', exact: true }).click();
  await expect(page.locator('.co-toast--success').last()).toContainText('Pack imported');
  await expect(page).toHaveURL(/\/parsers\/packs\/cove-mail$/);
  await expect(page.getByRole('heading', { level: 1, name: 'cove-mail' })).toBeVisible();
  await expect(page.getByText('Custom', { exact: true }).first()).toBeVisible();
  expect(errors()).toEqual([]);
});

test('parsers: loading, empty and error states are designed', async ({ page }) => {
  await stubApi(page, { me: ADMIN });
  const fake = await installFakeApi(page);
  const ingest = await installIngestApi(page);
  await installParserApi(page, { fake, ingest }, { packs: [] });
  await setView(page, 1440, 'light');
  await page.goto('/parsers');
  await expect(page.getByRole('heading', { level: 3, name: 'No parser packs' })).toBeVisible();
  await expect(page.locator('.co-empty').getByRole('button', { name: 'Import pack' })).toBeVisible();
  await expectAccessible(page);
  await page.screenshot({ path: 'screenshots/parsers-empty-1440-light.png' });

  let release: () => void = () => undefined;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route('**/api/v1/packs?**', async (route) => {
    await gate;
    await route.fulfill({ status: 500, headers: { 'content-type': 'application/problem+json' }, body: JSON.stringify({ title: 'Internal Server Error', status: 500, detail: 'The database did not answer in time.', request_id: 'req-7c41d2-500' }) });
  });
  await page.reload();
  await expect(page.locator('tbody[aria-busy="true"]')).toBeVisible();
  await page.screenshot({ path: 'screenshots/parsers-loading-1440-light.png' });
  release();
  await expect(page.getByRole('alert')).toContainText('req-7c41d2-500');
  await expectAccessible(page);
  await page.screenshot({ path: 'screenshots/parsers-error-1440-light.png' });
  // An unknown pack inside the shell.
  await page.unroute('**/api/v1/packs?**');
  await page.goto('/parsers/packs/nope');
  await expect(page.getByRole('heading', { level: 1, name: 'Pack not found' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'All packs' })).toBeVisible();
});

test('parsers: the technician has the same screens', async ({ page }) => {
  await stubApi(page, { me: TECHNICIAN });
  await installAll(page);
  await setView(page, 390, 'light');
  await page.goto('/parsers');
  await expect(page.getByRole('heading', { level: 1, name: 'Parsers' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Import pack' })).toBeVisible();
  await page.getByRole('link', { name: 'Test bench' }).click();
  await expect(page.getByRole('heading', { level: 1, name: 'Test bench' })).toBeVisible();
  await expectNoHorizontalOverflow(page);
  await page.goto(`/parsers/packs/${HALDEN_PACK.id}`);
  await expect(page.locator('.cm-content')).toHaveAttribute('contenteditable', 'true');
  await expect(page.getByRole('button', { name: 'Save pack' })).toBeVisible();
  await expectNoHorizontalOverflow(page);
});
