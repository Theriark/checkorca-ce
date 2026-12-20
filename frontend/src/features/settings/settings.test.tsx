import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

import { strings } from '../../strings';
import { makeDigestSettings, makeStatus } from '../../test/fixtures';
import { ADMIN, holdFetch, renderApp, stubFetch, warmUpApp } from '../../test/render';

const ME = { 'GET /api/v1/auth/me': { status: 200, body: ADMIN } };
const STATUS = { 'GET /api/v1/system/status': { status: 200, body: makeStatus() } };
const SETTINGS = makeDigestSettings();

// The cold first render of the shell happens here, not in the first test.
beforeAll(warmUpApp);

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('/settings', () => {
  it('shows a skeleton that announces loading while the settings are held', async () => {
    stubFetch({ ...ME, ...STATUS, 'GET /api/v1/settings': { status: 200, body: SETTINGS } });
    const release = holdFetch('/settings');
    renderApp('/settings');
    expect(await screen.findByRole('heading', { level: 1, name: strings.settings.title })).toBeTruthy();
    const skeleton = await screen.findByRole('status', { busy: true });
    expect(skeleton.textContent).toContain(strings.states.loading);
    expect(screen.queryByRole('heading', { level: 2, name: strings.settings.digestTitle })).toBeNull();
    expect(screen.queryByRole('alert')).toBeNull();
    release();
    expect(await screen.findByRole('heading', { level: 2, name: strings.settings.digestTitle })).toBeTruthy();
    expect(screen.queryByRole('status', { busy: true })).toBeNull();
  });

  it('shows the digest card with the stored settings', async () => {
    stubFetch({ ...ME, ...STATUS, 'GET /api/v1/settings': { status: 200, body: SETTINGS } });
    renderApp('/settings');
    expect(await screen.findByRole('heading', { level: 1, name: strings.settings.title })).toBeTruthy();
    const card = (await screen.findByRole('heading', { level: 2, name: strings.settings.digestTitle })).closest('section') as HTMLElement;
    const time = within(card).getByLabelText(strings.settings.digestTime) as HTMLInputElement;
    expect(time.value).toBe('07:00');
    // A 24-hour HH:MM field, as the help text says: not the native time
    // control, which shows 07:00 AM in an en-US browser.
    expect(time.type).toBe('text');
    expect(time.getAttribute('inputmode')).toBe('numeric');
    expect(time.getAttribute('maxlength')).toBe('5');
    expect(new RegExp(`^${time.getAttribute('pattern') ?? ''}$`).test('19:45')).toBe(true);
    expect(new RegExp(`^${time.getAttribute('pattern') ?? ''}$`).test('7:45 PM')).toBe(false);
    expect((within(card).getByLabelText(strings.settings.digestZone) as HTMLInputElement).value).toBe('Europe/Lisbon');
    expect(within(card).getByRole('switch', { name: strings.settings.reminder })).toBeTruthy();
    expect((within(card).getByRole('switch', { name: strings.settings.reminder }) as HTMLInputElement).checked).toBe(false);
    expect(within(card).getByRole('button', { name: strings.settings.save })).toBeTruthy();
    // Edition and Licences are built (C12-F): no later-phase card is left,
    // and the sub-navigation leads to every Settings page.
    expect(screen.getAllByRole('heading', { level: 2 }).map((heading) => heading.textContent)).toEqual([strings.settings.digestTitle, strings.settings.retentionTitle]);
    expect(screen.queryByText(strings.placeholder.lead)).toBeNull();
    const nav = screen.getByRole('navigation', { name: strings.settingsNav.label });
    expect(within(nav).getAllByRole('link').map((link) => link.textContent)).toEqual([
      strings.settingsNav.general,
      strings.settingsNav.users,
      strings.settingsNav.tokens,
      strings.settingsNav.edition,
      strings.settingsNav.licences,
    ]);
  });

  it('saves only what changed, with the CSRF header, and toasts', async () => {
    const user = userEvent.setup();
    const { calls } = stubFetch({
      ...ME,
      ...STATUS,
      'GET /api/v1/settings': { status: 200, body: SETTINGS },
      'PATCH /api/v1/settings': { status: 200, body: { ...SETTINGS, digest_time_local: '08:30', reminder_24h: true } },
    });
    renderApp('/settings');
    const card = await screen.findByRole('heading', { level: 2, name: strings.settings.digestTitle }).then((heading) => heading.closest('section') as HTMLElement);
    await user.clear(within(card).getByLabelText(strings.settings.digestTime));
    await user.type(within(card).getByLabelText(strings.settings.digestTime), '08:30');
    await user.click(within(card).getByRole('switch', { name: strings.settings.reminder }));
    await user.click(within(card).getByRole('button', { name: strings.settings.save }));
    await waitFor(() => expect(calls.some((call) => call.method === 'PATCH' && call.url.endsWith('/settings'))).toBe(true));
    const patch = calls.find((call) => call.method === 'PATCH' && call.url.endsWith('/settings'));
    expect(JSON.parse(String(patch?.init?.body))).toEqual({ digest_time_local: '08:30', reminder_24h: true });
    expect(new Headers(patch?.init?.headers).get('X-CSRF-Token')).toBe(ADMIN.csrf_token);
    expect((await screen.findByText(strings.settings.saved)).closest('.co-toast--success')).toBeTruthy();
  });

  it('says nothing changed instead of sending an empty patch', async () => {
    const user = userEvent.setup();
    const { calls } = stubFetch({ ...ME, ...STATUS, 'GET /api/v1/settings': { status: 200, body: SETTINGS } });
    renderApp('/settings');
    await screen.findByRole('heading', { level: 2, name: strings.settings.digestTitle });
    await user.click(screen.getByRole('button', { name: strings.settings.save }));
    expect((await screen.findByText(strings.settings.unchanged)).closest('.co-toast--info')).toBeTruthy();
    expect(calls.filter((call) => call.method === 'PATCH')).toHaveLength(0);
  });

  it('rejects a wrong time and an unknown zone before sending anything', async () => {
    const user = userEvent.setup();
    const { calls } = stubFetch({ ...ME, ...STATUS, 'GET /api/v1/settings': { status: 200, body: SETTINGS } });
    renderApp('/settings');
    const card = await screen.findByRole('heading', { level: 2, name: strings.settings.digestTitle }).then((heading) => heading.closest('section') as HTMLElement);
    fireEvent.change(within(card).getByLabelText(strings.settings.digestTime), { target: { value: '' } });
    await user.click(within(card).getByLabelText(strings.settings.digestZone));
    await user.type(within(card).getByLabelText(strings.settings.digestZone), 'Mars/Olympus');
    await user.click(within(card).getByRole('button', { name: strings.settings.save }));
    expect(await within(card).findByText(strings.settings.digestTimeInvalid)).toBeTruthy();
    expect(await within(card).findByText(strings.settings.digestZoneUnknown)).toBeTruthy();
    expect(calls.filter((call) => call.method === 'PATCH')).toHaveLength(0);
  });

  it('searches the IANA zones: typing filters, the keyboard picks, a miss says so', async () => {
    const user = userEvent.setup();
    stubFetch({ ...ME, ...STATUS, 'GET /api/v1/settings': { status: 200, body: SETTINGS } });
    renderApp('/settings');
    const card = await screen.findByRole('heading', { level: 2, name: strings.settings.digestTitle }).then((heading) => heading.closest('section') as HTMLElement);
    const zone = within(card).getByLabelText(strings.settings.digestZone) as HTMLInputElement;
    await user.clear(zone);
    // Typing opens the listbox of matches; the list is labelled for the
    // screen reader and says when more are behind the typing.
    await user.type(zone, 'lisb');
    const list = await within(card).findByRole('listbox', { name: strings.settings.zoneResults });
    expect(within(list).getAllByRole('option').length).toBeGreaterThan(0);
    expect(within(list).getAllByRole('option')[0]?.textContent).toBe('Europe/Lisbon');
    await user.type(zone, '{ArrowDown}');
    await user.type(zone, '{Enter}');
    expect(zone.value).toBe('Europe/Lisbon');
    // A word no zone matches gets its own sentence.
    await user.clear(zone);
    await user.type(zone, 'zzzzzz');
    expect(await within(card).findByText(strings.settings.zoneNoMatch)).toBeTruthy();
    // A zone the browser does not know is refused on save.
    await user.clear(zone);
    await user.type(zone, 'Europe/Known_By_Nobody');
    await user.click(within(card).getByRole('button', { name: strings.settings.save }));
    expect(await within(card).findByText(strings.settings.digestZoneUnknown)).toBeTruthy();
  });

  it('shows the load error with the request id and retries', async () => {
    const user = userEvent.setup();
    let attempts = 0;
    stubFetch({
      ...ME,
      ...STATUS,
      'GET /api/v1/settings': () => {
        attempts += 1;
        return attempts === 1
          ? { status: 500, body: { title: 'Internal Server Error', status: 500, detail: 'The database did not answer in time.', request_id: 'req-set' } }
          : { status: 200, body: SETTINGS };
      },
    });
    renderApp('/settings');
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('req-set');
    await user.click(within(alert).getByRole('button', { name: strings.states.retry }));
    expect(await screen.findByRole('heading', { level: 2, name: strings.settings.digestTitle })).toBeTruthy();
  });

  it('puts the API field errors under the form fields', async () => {
    const user = userEvent.setup();
    stubFetch({
      ...ME,
      ...STATUS,
      'GET /api/v1/settings': { status: 200, body: SETTINGS },
      'PATCH /api/v1/settings': {
        status: 422,
        body: { title: 'Invalid settings', status: 422, detail: 'The time zone must be an IANA zone.', errors: [{ field: 'body.digest_timezone', message: 'The time zone must be an IANA zone.' }] },
      },
    });
    renderApp('/settings');
    const card = await screen.findByRole('heading', { level: 2, name: strings.settings.digestTitle }).then((heading) => heading.closest('section') as HTMLElement);
    await user.click(within(card).getByRole('switch', { name: strings.settings.reminder }));
    await user.click(within(card).getByRole('button', { name: strings.settings.save }));
    expect((await within(card).findAllByText('The time zone must be an IANA zone.')).length).toBeGreaterThan(0);
  });

  describe('retention', () => {
    const retentionCard = () =>
      screen.findByRole('heading', { level: 2, name: strings.settings.retentionTitle }).then((heading) => heading.closest('section') as HTMLElement);

    // Each field's accessible name carries the unit the field shows.
    const dayField = (card: HTMLElement, label: string) => within(card).getByRole('textbox', { name: `${label} (days)` });

    it('names the unit of every retention field for the screen reader', async () => {
      stubFetch({ ...ME, ...STATUS, 'GET /api/v1/settings': { status: 200, body: SETTINGS } });
      renderApp('/settings');
      const card = await retentionCard();
      expect(within(card).getByRole('textbox', { name: /Raw messages.*days/ })).toBeTruthy();
      expect(within(card).getByRole('textbox', { name: /Results and history.*days/ })).toBeTruthy();
      expect(within(card).getByRole('textbox', { name: /Audit log.*days/ })).toBeTruthy();
    });

    it('shows the three stored retention periods with their help text', async () => {
      stubFetch({ ...ME, ...STATUS, 'GET /api/v1/settings': { status: 200, body: SETTINGS } });
      renderApp('/settings');
      const card = await retentionCard();
      expect((dayField(card, strings.settings.retentionRaw) as HTMLInputElement).value).toBe('30');
      expect((dayField(card, strings.settings.retentionResults) as HTMLInputElement).value).toBe('90');
      expect((dayField(card, strings.settings.retentionAudit) as HTMLInputElement).value).toBe('365');
      // The help text is tied to its field for the screen reader.
      expect(dayField(card, strings.settings.retentionResults).getAttribute('aria-describedby')).toBeTruthy();
      expect(within(card).getByText(strings.settings.retentionResultsHint)).toBeTruthy();
      expect(within(card).getByRole('button', { name: strings.settings.retentionSave })).toBeTruthy();
    });

    it('refuses 22 days of results before sending and moves the focus to the field', async () => {
      const user = userEvent.setup();
      const { calls } = stubFetch({ ...ME, ...STATUS, 'GET /api/v1/settings': { status: 200, body: SETTINGS } });
      renderApp('/settings');
      const card = await retentionCard();
      const results = dayField(card, strings.settings.retentionResults);
      const audit = dayField(card, strings.settings.retentionAudit);
      await user.clear(results);
      await user.type(results, '22');
      await user.clear(audit);
      await user.type(audit, '1.5');
      await user.click(within(card).getByRole('button', { name: strings.settings.retentionSave }));
      expect(await within(card).findByText(strings.settings.retentionResultsRange)).toBeTruthy();
      expect(within(card).getByText(strings.settings.retentionWhole)).toBeTruthy();
      expect(results.getAttribute('aria-invalid')).toBe('true');
      expect(document.activeElement).toBe(results);
      expect(calls.filter((call) => call.method === 'PATCH')).toHaveLength(0);
    });

    it('saves only the changed periods as integers, with the CSRF header, and keeps the digest form', async () => {
      const user = userEvent.setup();
      const { calls } = stubFetch({
        ...ME,
        ...STATUS,
        'GET /api/v1/settings': { status: 200, body: SETTINGS },
        'PATCH /api/v1/settings': { status: 200, body: { ...SETTINGS, retention_raw_days: 0, retention_results_days: 23 } },
      });
      renderApp('/settings');
      const card = await retentionCard();
      // A digest change in progress survives the retention save.
      const digest = screen.getByRole('heading', { level: 2, name: strings.settings.digestTitle }).closest('section') as HTMLElement;
      await user.clear(within(digest).getByLabelText(strings.settings.digestTime));
      await user.type(within(digest).getByLabelText(strings.settings.digestTime), '09:15');
      await user.clear(dayField(card, strings.settings.retentionRaw));
      await user.type(dayField(card, strings.settings.retentionRaw), '0');
      await user.clear(dayField(card, strings.settings.retentionResults));
      await user.type(dayField(card, strings.settings.retentionResults), '23');
      await user.click(within(card).getByRole('button', { name: strings.settings.retentionSave }));
      expect((await screen.findByText(strings.settings.retentionSaved)).closest('.co-toast--success')).toBeTruthy();
      const patch = calls.find((call) => call.method === 'PATCH' && call.url.endsWith('/settings'));
      expect(JSON.parse(String(patch?.init?.body))).toEqual({ retention_raw_days: 0, retention_results_days: 23 });
      expect(new Headers(patch?.init?.headers).get('X-CSRF-Token')).toBe(ADMIN.csrf_token);
      expect((within(digest).getByLabelText(strings.settings.digestTime) as HTMLInputElement).value).toBe('09:15');
      expect((dayField(card, strings.settings.retentionResults) as HTMLInputElement).value).toBe('23');
    });

    it('says nothing changed instead of sending an empty patch', async () => {
      const user = userEvent.setup();
      const { calls } = stubFetch({ ...ME, ...STATUS, 'GET /api/v1/settings': { status: 200, body: SETTINGS } });
      renderApp('/settings');
      const card = await retentionCard();
      await user.click(within(card).getByRole('button', { name: strings.settings.retentionSave }));
      expect((await screen.findByText(strings.settings.unchanged)).closest('.co-toast--info')).toBeTruthy();
      expect(calls.filter((call) => call.method === 'PATCH')).toHaveLength(0);
    });

    it("shows the server's 422 message under the field it names and focuses it", async () => {
      const user = userEvent.setup();
      stubFetch({
        ...ME,
        ...STATUS,
        'GET /api/v1/settings': { status: 200, body: SETTINGS },
        'PATCH /api/v1/settings': {
          status: 422,
          body: {
            title: 'Invalid request',
            status: 422,
            detail: 'One or more fields are invalid.',
            errors: [{ field: 'body.retention_audit_days', message: 'Input should be less than or equal to 3650' }],
          },
        },
      });
      renderApp('/settings');
      const card = await retentionCard();
      const audit = dayField(card, strings.settings.retentionAudit);
      await user.clear(audit);
      await user.type(audit, '400');
      await user.click(within(card).getByRole('button', { name: strings.settings.retentionSave }));
      const message = await within(card).findByText('Input should be less than or equal to 3650');
      expect(audit.getAttribute('aria-describedby')).toContain(message.id);
      expect(audit.getAttribute('aria-invalid')).toBe('true');
      expect(document.activeElement).toBe(audit);
      expect(dayField(card, strings.settings.retentionResults).getAttribute('aria-invalid')).toBeNull();
    });

    it('shows a save failure without field errors above the form', async () => {
      const user = userEvent.setup();
      stubFetch({
        ...ME,
        ...STATUS,
        'GET /api/v1/settings': { status: 200, body: SETTINGS },
        'PATCH /api/v1/settings': { status: 500, body: { title: 'Internal Server Error', status: 500, detail: 'The database did not answer in time.', request_id: 'req-ret' } },
      });
      renderApp('/settings');
      const card = await retentionCard();
      await user.clear(dayField(card, strings.settings.retentionRaw));
      await user.type(dayField(card, strings.settings.retentionRaw), '60');
      await user.click(within(card).getByRole('button', { name: strings.settings.retentionSave }));
      expect((await within(card).findAllByText(/req-ret/)).length).toBeGreaterThan(0);
    });
  });
});
