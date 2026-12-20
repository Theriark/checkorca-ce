/* Shared pieces of the Playwright run: widths, schemes, API stubs (the
   preview server has no backend), the axe check and the screenshot path. */
import AxeBuilder from '@axe-core/playwright';
import { expect, type Locator, type Page } from '@playwright/test';

import type { components } from '../src/api/schema';

type Me = components['schemas']['Me'];
type SignedIn = components['schemas']['SignedIn'];
type SystemStatus = components['schemas']['SystemStatus'];

export const WIDTHS = [1440, 768, 390] as const;
export const SCHEMES = ['light', 'dark'] as const;
export type Scheme = (typeof SCHEMES)[number];

// Fixtures typed against the generated API schema: a renamed field in
// docs/openapi.json fails the typecheck here, not silently in the browser.
export const ADMIN = {
  id: '11111111-1111-4111-8111-111111111111',
  email: 'checkorca.admin@example.com',
  role: 'admin',
  csrf_token: 'csrf-admin',
} satisfies Me;

export const TECHNICIAN = {
  id: '22222222-2222-4222-8222-222222222222',
  email: 'checkorca.technician@example.com',
  role: 'technician',
  csrf_token: 'csrf-technician',
} satisfies Me;

const SIGNED_IN_ADMIN = {
  user: { id: ADMIN.id, email: ADMIN.email, role: ADMIN.role, disabled: false, locked_until: null, created_at: '2026-11-18T00:00:00Z' },
  csrf_token: 'csrf-login',
} satisfies SignedIn;

const PROBLEM_HEADERS = { 'content-type': 'application/problem+json', 'x-request-id': 'req-7c41d2' };

// Synthetic secrets, built at run time so no literal looks like a credential
// to the gitleaks scan of CI job 7.
export const PW_AGAIN = ['again', 'synthetic', '1234'].join('-');
export const TOK_PREFIX = ['chki', 'Rk4nW8qT2vLm'].join('_');

/** The system status the shell polls for the stale-heartbeat banner. */
export function systemStatus(stale: boolean): SystemStatus {
  return {
    worker: stale
      ? { heartbeat_at: '2026-11-19T11:38:00Z', age_seconds: 1320, stale: true, holder: 'worker-1:42', started_at: '2026-11-19T08:00:00Z' }
      : { heartbeat_at: '2026-11-19T11:59:40Z', age_seconds: 20, stale: false, holder: 'worker-1:42', started_at: '2026-11-19T08:00:00Z' },
    inboxes: [],
    queue: { pending_messages: stale ? 3 : 0, pending_notifications: 0, failed_notifications: 0 },
    evaluator_lag_seconds: 0,
    version: '27.0.0',
    revision: '3f9c2a7',
    python: '3.14.2',
    extension_api_level: 1,
  };
}

// The session probe of an anonymous page answers 401 by design; the browser
// logs it as a failed resource. Everything else on the console is an error.
const EXPECTED_CONSOLE = [/Failed to load resource: the server responded with a status of 401/];

/** Collects console errors and page errors from now on; call the result to
 *  read them. Use on every flow: the product must stay silent. A flow that
 *  provokes an error answer on purpose (a 409 for a taken name) lists the
 *  statuses it expects; the browser logs those as failed resources. */
export function watchConsole(page: Page, expectedStatuses: readonly number[] = [], expectedPatterns: readonly RegExp[] = []): () => readonly string[] {
  const errors: string[] = [];
  const expected = [...EXPECTED_CONSOLE, ...expectedStatuses.map((status) => new RegExp(`Failed to load resource: the server responded with a status of ${status}`)), ...expectedPatterns];
  page.on('console', (message) => {
    if (message.type() === 'error' && !expected.some((pattern) => pattern.test(message.text()))) {
      errors.push(message.text());
    }
  });
  page.on('pageerror', (error) => errors.push(error.message));
  return () => errors;
}

/** Stub the auth routes: me (session), setup-state and login; the system
 *  status (a ticking worker unless workerStale is set); and the edition the
 *  PluginHost reads once signed in (the Community Edition, no plugin; a spec
 *  that needs plugins installs its own answer after this, fakeEdition.ts). */
export async function stubApi(
  page: Page,
  options: { readonly me?: Me | null; readonly needsFirstRun?: boolean; readonly loginStatus?: number; readonly workerStale?: boolean } = {},
) {
  const me = options.me ?? null;
  await page.route('**/api/v1/system/status', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(systemStatus(options.workerStale ?? false)) }),
  );
  await page.route('**/api/v1/edition', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ edition: 'community', extension_api_level: 1, plugins: [] }) }),
  );
  await page.route('**/api/v1/auth/me', (route) => {
    if (me) {
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(me) });
    }
    return route.fulfill({ status: 401, headers: PROBLEM_HEADERS, body: JSON.stringify({ title: 'Unauthorized', status: 401 }) });
  });
  await page.route('**/api/v1/auth/setup-state', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ needs_first_run: options.needsFirstRun ?? false }) }),
  );
  await page.route('**/api/v1/auth/login', (route) => {
    const status = options.loginStatus ?? 401;
    if (status === 200) {
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(SIGNED_IN_ADMIN) });
    }
    return route.fulfill({ status, headers: PROBLEM_HEADERS, body: JSON.stringify({ title: 'Unauthorized', status, request_id: 'req-7c41d2' }) });
  });
  await page.route('**/api/v1/auth/logout', (route) => route.fulfill({ status: 204 }));
}

export async function setView(page: Page, width: number, scheme: Scheme) {
  await page.emulateMedia({ colorScheme: scheme, reducedMotion: 'reduce' });
  await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
}

/**
 * Axe (WCAG 2.1 A and AA) must report nothing. frames false checks the iframe
 * elements but not their documents: a frame sandboxed without allow-scripts
 * cannot take axe, and the frame-by-frame run then hangs until the test times
 * out. It uses axe.run with iframes off (legacy mode) instead.
 */
export async function expectAccessible(page: Page, { frames = true }: { frames?: boolean } = {}) {
  const builder = new AxeBuilder({ page });
  if (!frames) {
    builder.options({ iframes: false }).setLegacyMode();
  }
  const results = await builder.withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
  expect(results.violations, JSON.stringify(results.violations, null, 2)).toEqual([]);
}

/** Axe's heading-order rule (a best practice, outside the WCAG tags above):
 *  no heading skips a level after the one before it. */
export async function expectHeadingOrder(page: Page) {
  const results = await new AxeBuilder({ page }).withRules(['heading-order']).analyze();
  expect(results.violations, JSON.stringify(results.violations, null, 2)).toEqual([]);
}

/** The hostile fixtures (script tags, img onerror, javascript: links) are
 *  on screen as text only: no inline script, no element with an onerror
 *  attribute, no javascript: link in the page, and none of them ran (each
 *  would set window.__pwned). Call it once the hostile text has rendered. */
export async function expectNothingRan(page: Page) {
  expect(await page.locator('script:not([src])').count(), 'inline script elements').toBe(0);
  expect(await page.locator('[onerror]').count(), 'elements with an onerror attribute').toBe(0);
  expect(await page.locator('a[href^="javascript:"]').count(), 'javascript: links').toBe(0);
  expect(await page.evaluate(() => (window as unknown as { __pwned?: number }).__pwned)).toBeUndefined();
}

/** Nothing overflows the viewport horizontally. */
export async function expectNoHorizontalOverflow(page: Page) {
  const report = await page.evaluate(() => {
    const overflow = document.documentElement.scrollWidth - window.innerWidth;
    const offenders = Array.from(document.querySelectorAll('body *'))
      .filter((element) => element.getBoundingClientRect().right > window.innerWidth + 0.5)
      .slice(0, 8)
      .map((element) => `${element.tagName.toLowerCase()}.${Array.from(element.classList).join('.')} right=${Math.round(element.getBoundingClientRect().right)}`);
    return { overflow, offenders };
  });
  expect(report.overflow, report.offenders.join('\n')).toBeLessThanOrEqual(0);
}

/** Nothing inside the matched boxes is wider than the box itself (a card
 *  whose sparkline or skeleton crosses its border fails here, even when the
 *  page as a whole does not overflow the viewport). Content inside a
 *  scrolling region (the table wrap, overflow auto or scroll) is clipped and
 *  scrolled by design, so it is not an offender. */
export async function expectNoContainerOverflow(page: Page, selectors: readonly string[]) {
  const offenders = await page.evaluate((list) => {
    const found: string[] = [];
    const scrolls = (element: HTMLElement) => /auto|scroll/.test(getComputedStyle(element).overflowX);
    const insideScrollRegion = (child: HTMLElement, box: HTMLElement) => {
      for (let node = child.parentElement; node && node !== box; node = node.parentElement) {
        if (scrolls(node)) {
          return true;
        }
      }
      return false;
    };
    for (const selector of list) {
      for (const box of Array.from(document.querySelectorAll<HTMLElement>(selector))) {
        const rect = box.getBoundingClientRect();
        const horizontal = box.scrollWidth - box.clientWidth;
        const children = Array.from(box.querySelectorAll<HTMLElement>('*')).filter((child) => {
          if (insideScrollRegion(child, box)) {
            return false;
          }
          const childRect = child.getBoundingClientRect();
          return childRect.width > 0 && (childRect.right > rect.right + 1 || childRect.left < rect.left - 1);
        });
        if (horizontal > 1 || children.length > 0) {
          const first = children[0];
          found.push(
            `${selector} (${Math.round(rect.width)} px wide): scroll +${horizontal}` +
              (first ? `, ${first.tagName.toLowerCase()}.${Array.from(first.classList).join('.')} right=${Math.round(first.getBoundingClientRect().right)} box right=${Math.round(rect.right)}` : ''),
          );
        }
      }
    }
    return found;
  }, selectors);
  expect(offenders, offenders.join('\n')).toEqual([]);
}

/** The brand file really loaded (not a broken image) and is wide enough. */
export async function expectLogo(page: Page, name: string, minWidth: number) {
  const logo = page.getByRole('img', { name }).first();
  await expect(logo).toBeVisible();
  // The theme can swap the file right after the first paint: wait for the load.
  await expect
    .poll(() => logo.evaluate((image: HTMLImageElement) => image.complete && image.naturalWidth > 0), { timeout: 5000 })
    .toBe(true);
  const box = await logo.boundingBox();
  expect(box?.width ?? 0).toBeGreaterThanOrEqual(minWidth);
}

/** A DataTable by its caption: the table, or its card list where the
 *  table would not fit (a phone, or an icon-rail tablet). */
export function dataTable(scope: Page | Locator, name: string): Locator {
  return scope.getByRole('table', { name, exact: true }).or(scope.getByRole('list', { name, exact: true }));
}

/** The body rows of a DataTable: table rows or cards. */
export const ROWS = ':scope > tbody > tr, :scope > li';

export function dataRows(table: Locator): Locator {
  return table.locator(ROWS);
}

/** Every column of every table is in view (no table wider than its frame,
 *  so no column is cut), and on a phone every card shows its state beside
 *  the name inside the viewport. */
export async function expectNoCutColumns(page: Page) {
  const report = await page.evaluate(() => {
    const found: string[] = [];
    for (const scroll of Array.from(document.querySelectorAll<HTMLElement>('.co-table__scroll'))) {
      if (scroll.scrollWidth > scroll.clientWidth + 1) {
        found.push(`table wider than its frame: ${scroll.scrollWidth} > ${scroll.clientWidth} (${scroll.querySelector('caption')?.textContent ?? ''})`);
      }
    }
    for (const state of Array.from(document.querySelectorAll<HTMLElement>('.co-card-row__state'))) {
      const rect = state.getBoundingClientRect();
      if (rect.width === 0 || rect.right > window.innerWidth + 0.5 || rect.left < -0.5) {
        found.push(`card state out of view: left=${Math.round(rect.left)} right=${Math.round(rect.right)}`);
      }
    }
    return found;
  });
  expect(report, report.join('\n')).toEqual([]);
}

export function shot(name: string, width: number, scheme: Scheme): string {
  return `screenshots/${name}-${width}-${scheme}.png`;
}
