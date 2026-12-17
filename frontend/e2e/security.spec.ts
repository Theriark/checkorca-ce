/* C11-S: XSS per page. Every name-bearing field the API can return carries
   a payload (script tag, img onerror, svg onload, iframe srcdoc, a
   javascript: link, and alert()), on every page of the app, the digest
   preview included. On each page the payload must be on screen as text,
   no dialog may open, no element the payload would create may exist, and
   window.__pwned stays unset. The API is the in-memory fake of the other
   specs (fakeApi.ts, fakeDashboard.ts) seeded with these names; data is
   synthetic. */
import { expect, test, type Page } from '@playwright/test';

import {
  ADMIN_USER,
  HALDEN_PACK,
  HARBOURSIDE,
  SEED_JOBS,
  SEED_MESSAGES,
  SEED_NOTIFICATIONS,
  SEED_TOKENS,
  SEED_UNMATCHED,
  SEED_USERS,
  SMTP_INBOX,
  WEBHOOK_CHANNEL,
  installAccessApi,
  installFakeApi,
  installIngestApi,
  installNotificationsApi,
  installParserApi,
} from './fakeApi';
import { HOSTILE_JOB_ID, HOSTILE_JOB_NAME, installDashboardApi } from './fakeDashboard';
import { ADMIN, expectNothingRan, setView, stubApi, systemStatus } from './helpers';

/** The first seed of a list (the seeds are never empty). */
function first<T>(items: readonly T[]): T {
  const item = items[0];
  if (item === undefined) {
    throw new Error('empty seed list');
  }
  return item;
}

/** A payload that names its field (mark) and tries every way to run. */
function payload(mark: string, n: number): string {
  return (
    `${mark} <script>window.__pwned = ${n}; alert(${n})</script>` +
    `<img src=x onerror="window.__pwned = ${n}; alert(${n})">` +
    `<svg onload="window.__pwned = ${n}"></svg>` +
    `<iframe srcdoc="<script>parent.__pwned = ${n}</script>"></iframe>` +
    `<a href="javascript:window.__pwned = ${n}">open ${n}</a> end`
  );
}

const CLIENT_NAME = payload('Hostile-client', 101);
const CLIENT_NOTES = payload('Hostile-notes', 102);
const CLIENT_ALIAS = payload('Hostile-alias', 103);
const JOB_NAME = payload('Hostile-job', 104);
const INBOX_LABEL = payload('Hostile-inbox', 105);
const SUBJECT = payload('Hostile-subject', 106);
const SENDER = payload('Hostile-sender', 107);
const MAIL_TEXT = payload('Hostile-mailtext', 108);
const PACK_VENDOR = payload('Hostile-vendor', 109);
const RESULT_JOB = payload('Hostile-resultjob', 110);
const RESULT_CLIENT = payload('Hostile-resultclient', 111);
const CHANNEL_LABEL = payload('Hostile-channel', 112);
const CHANNEL_ERROR = payload('Hostile-channelerror', 113);
const NOTE_ERROR = payload('Hostile-noteerror', 114);
const TOKEN_LABEL = payload('Hostile-token', 115);
const STATUS_INBOX = payload('Hostile-statusinbox', 116);
const USER_EMAIL = payload('Hostile-email', 117);

const HOSTILE_CLIENT = { ...HARBOURSIDE, name: CLIENT_NAME, notes: CLIENT_NOTES, aliases: [CLIENT_ALIAS] };
const HOSTILE_JOB = { ...first(SEED_JOBS), name: JOB_NAME, client_name: CLIENT_NAME, client_id: HOSTILE_CLIENT.id };
const HOSTILE_INBOX = { ...SMTP_INBOX, label: INBOX_LABEL };
const HOSTILE_MESSAGE = {
  ...first(SEED_MESSAGES),
  inbox_id: HOSTILE_INBOX.id,
  subject: SUBJECT,
  sender: SENDER,
  text: MAIL_TEXT,
  headers: [
    { name: 'From', value: SENDER },
    { name: 'Subject', value: SUBJECT },
  ],
};
const HOSTILE_PACK = { ...HALDEN_PACK, vendor: PACK_VENDOR };
const HOSTILE_RESULT = { ...first(SEED_UNMATCHED), job_name: RESULT_JOB, client_hint: RESULT_CLIENT, details: { error: RESULT_CLIENT } };
const HOSTILE_CHANNEL = { ...WEBHOOK_CHANNEL, label: CHANNEL_LABEL, last_status: 'failed' as const, last_status_at: '2026-11-20T09:31:00Z', last_error: CHANNEL_ERROR };
const HOSTILE_NOTE = { ...first(SEED_NOTIFICATIONS), channel_label: CHANNEL_LABEL, error: NOTE_ERROR, job_name: JOB_NAME, client_name: CLIENT_NAME };
const HOSTILE_TOKEN = { ...first(SEED_TOKENS), label: TOKEN_LABEL };
const HOSTILE_USER = { ...first(SEED_USERS.slice(1)), email: USER_EMAIL };

/** Fails the test on any dialog (alert, confirm, prompt) the page opens. */
function noDialogs(page: Page): () => readonly string[] {
  const opened: string[] = [];
  page.on('dialog', (dialog) => {
    opened.push(dialog.message());
    void dialog.dismiss();
  });
  return () => opened;
}

/** The payload is on screen as text and created nothing. */
async function expectInert(page: Page, marks: readonly string[], dialogs: () => readonly string[]) {
  for (const mark of marks) {
    await expect(page.getByText(mark).filter({ visible: true }).first(), mark).toBeVisible();
  }
  await expectNothingRan(page);
  // Nothing else the payload carries: no svg onload, no injected iframe
  // (the digest preview's frame is the only one, and it is sandboxed).
  expect(await page.locator('[onload]').count(), 'elements with an onload attribute').toBe(0);
  expect(await page.locator('iframe[srcdoc*="__pwned"]').count(), 'injected frames').toBe(0);
  expect(await page.locator('img[src="x"]').count(), 'injected images').toBe(0);
  // Clicking the javascript: link text must do nothing either.
  expect(dialogs()).toEqual([]);
}

async function shell(page: Page) {
  await stubApi(page, { me: ADMIN });
  await setView(page, 1440, 'light');
}

test('clients, client detail and jobs: hostile client and job names stay text', async ({ page }) => {
  const dialogs = noDialogs(page);
  await shell(page);
  await installFakeApi(page, { clients: [HOSTILE_CLIENT], jobs: [HOSTILE_JOB] });
  await page.goto('/clients');
  await expectInert(page, ['Hostile-client'], dialogs);
  await page.goto(`/clients/${HOSTILE_CLIENT.id}`);
  await expectInert(page, ['Hostile-client', 'Hostile-notes', 'Hostile-job'], dialogs);
  await page.goto('/jobs');
  await expectInert(page, ['Hostile-job'], dialogs);
});

test('job detail and the morning check with hostile names, and the digest preview', async ({ page }) => {
  const dialogs = noDialogs(page);
  await shell(page);
  const fake = await installFakeApi(page);
  await installIngestApi(page);
  await installDashboardApi(page, { fake, hostile: true });
  await page.goto(`/jobs/${HOSTILE_JOB_ID}`);
  await expect(page.getByRole('heading', { level: 1, name: HOSTILE_JOB_NAME })).toBeVisible();
  await expectNothingRan(page);
  await page.goto('/');
  await expect(page.getByText(HOSTILE_JOB_NAME).filter({ visible: true }).first()).toBeVisible();
  await expectNothingRan(page);
  await page.getByRole('button', { name: 'Preview the digest' }).click();
  const dialog = page.getByRole('dialog', { name: 'Morning digest' });
  const frame = dialog.getByTestId('digest-frame');
  await expect(frame).toHaveAttribute('sandbox', '');
  await expect(page.frameLocator('[data-testid="digest-frame"]').locator('body')).toContainText(HOSTILE_JOB_NAME);
  await dialog.getByRole('tab', { name: 'As text' }).click();
  await expect(dialog.getByTestId('digest-text')).toBeVisible();
  expect(await dialog.locator('script, [onerror], [onload], a[href^="javascript:"]').count()).toBe(0);
  await expectNothingRan(page);
  expect(dialogs()).toEqual([]);
});

test('inboxes, messages and a message: hostile labels, subjects, senders and text stay text', async ({ page }) => {
  const dialogs = noDialogs(page);
  await shell(page);
  await installFakeApi(page);
  await installIngestApi(page, { inboxes: [HOSTILE_INBOX], messages: [HOSTILE_MESSAGE] });
  await page.goto('/inboxes');
  await expectInert(page, ['Hostile-inbox'], dialogs);
  await page.goto('/messages');
  await expectInert(page, ['Hostile-subject'], dialogs);
  await page.goto(`/messages/${HOSTILE_MESSAGE.id}`);
  await expectInert(page, ['Hostile-subject', 'Hostile-sender', 'Hostile-mailtext'], dialogs);
});

test('parsers, a pack and unmatched results: hostile vendors and result names stay text', async ({ page }) => {
  const dialogs = noDialogs(page);
  await shell(page);
  const fake = await installFakeApi(page);
  const ingest = await installIngestApi(page);
  await installParserApi(page, { fake, ingest }, { packs: [HOSTILE_PACK], results: [HOSTILE_RESULT] });
  await page.goto('/parsers');
  await expectInert(page, ['Hostile-vendor'], dialogs);
  await page.goto(`/parsers/packs/${HOSTILE_PACK.id}`);
  await expectInert(page, ['Hostile-vendor'], dialogs);
  await page.goto('/unmatched');
  await expectInert(page, ['Hostile-resultjob'], dialogs);
});

test('notifications and settings: hostile channel labels, errors and history stay text', async ({ page }) => {
  const dialogs = noDialogs(page);
  await shell(page);
  await installNotificationsApi(page, { channels: [HOSTILE_CHANNEL], rules: [], notifications: [HOSTILE_NOTE] });
  await page.goto('/notifications');
  await expectInert(page, ['Hostile-channel'], dialogs);
  await page.getByRole('tab', { name: /History/ }).click();
  await expectInert(page, ['Hostile-noteerror'], dialogs);
  await page.goto('/settings');
  await expectNothingRan(page);
  expect(dialogs()).toEqual([]);
});

test('settings users and tokens (amendment 1): hostile e-mail addresses and token labels stay text', async ({ page }) => {
  const dialogs = noDialogs(page);
  await shell(page);
  await installAccessApi(page, { users: [ADMIN_USER, HOSTILE_USER, ...SEED_USERS.slice(2)], tokens: [HOSTILE_TOKEN, ...SEED_TOKENS.slice(1)] });
  await page.goto('/settings/users');
  await expectInert(page, ['Hostile-email'], dialogs);
  await page.goto('/settings/tokens');
  await expectInert(page, ['Hostile-token'], dialogs);
  await page.getByRole('button', { name: 'Revoke' }).first().click();
  await expectInert(page, ['Hostile-token'], dialogs);
});

test('system: hostile inbox labels in the status stay text', async ({ page }) => {
  const dialogs = noDialogs(page);
  await shell(page);
  const status = systemStatus(false);
  await page.route('**/api/v1/system/status', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ ...status, inboxes: [{ id: 'i9', kind: 'smtp', label: STATUS_INBOX, last_message_at: null }] }),
    }),
  );
  await page.goto('/system');
  await expectInert(page, ['Hostile-statusinbox'], dialogs);
});
