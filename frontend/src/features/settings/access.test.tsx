// Users and API tokens (C11-F): every state of both pages, the admin-only
// gate, and the created token's value kept out of the query cache.
import { QueryClient } from '@tanstack/react-query';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

import type { TokenOut, UserOut } from '../../api/users';
import { strings } from '../../strings';
import { makeStatus } from '../../test/fixtures';
import { ADMIN, TECHNICIAN, fillText, holdFetch, renderApp, renderWithProviders, stubFetch, warmUpApp } from '../../test/render';
import { TokenDialog } from './TokenDialog';

const ME = { 'GET /api/v1/auth/me': { status: 200, body: ADMIN } };
const STATUS = { 'GET /api/v1/system/status': { status: 200, body: makeStatus() } };

function makeUser(overrides: Partial<UserOut> = {}): UserOut {
  return { id: 'u1000000-0000-4000-8000-000000000001', email: 'tech.one@example.com', role: 'technician', disabled: false, locked_until: null, created_at: '2026-11-10T09:00:00Z', ...overrides };
}

function makeToken(overrides: Partial<TokenOut> = {}): TokenOut {
  return { id: 't1000000-0000-4000-8000-000000000001', label: 'Veeam post-job script', scope: 'ingest', created_by: ADMIN.id, created_at: '2026-11-12T10:00:00Z', last_used_at: '2026-11-19T23:04:00Z', revoked_at: null, ...overrides };
}

const SELF = makeUser({ id: ADMIN.id, email: ADMIN.email, role: 'admin', created_at: '2026-11-01T08:00:00Z' });
const TECH = makeUser();
const OFF = makeUser({ id: 'u1000000-0000-4000-8000-000000000002', email: 'gone.away@example.com', disabled: true });
const LOCKED = makeUser({ id: 'u1000000-0000-4000-8000-000000000003', email: 'locked.out@example.com', locked_until: '2099-01-01T10:05:00Z' });
const USERS = { items: [SELF, TECH, OFF, LOCKED], next_cursor: null };

const ACTIVE_TOKEN = makeToken();
const READ_TOKEN = makeToken({ id: 't1000000-0000-4000-8000-000000000002', label: 'Grafana dashboard', scope: 'read', created_by: null, last_used_at: null });
const REVOKED_TOKEN = makeToken({ id: 't1000000-0000-4000-8000-000000000003', label: 'Old laptop script', revoked_at: '2026-11-18T08:00:00Z' });
const TOKENS = { items: [ACTIVE_TOKEN, READ_TOKEN, REVOKED_TOKEN], next_cursor: null };
// A fake value, built at run time so no literal looks like a credential.
const FAKE_VALUE = ['chk', 'FAKE', 'vitest', 'value', '0000'].join('_');
// Synthetic passwords, built the same way for the gitleaks scan of CI job 7.
const PW_INITIAL = ['synthetic', 'pass', '1234'].join('-');
const PW_SHORT = 'short';
const PW_TAIL = ['', 'and', 'long', 'enough'].join('-');

const problem = (status: number, title: string, detail?: string, extra: Record<string, unknown> = {}) => ({ status, body: { type: 'about:blank', title, status, detail: detail ?? null, ...extra } });

// The cold first render of the shell happens here, not in the first test.
beforeAll(warmUpApp);

afterEach(() => {
  vi.unstubAllGlobals();
});

/** Holds every request whose method and URL match until the returned
 *  function is called (holdFetch holds by URL only). */
function holdRequest(method: string, fragment: string): () => void {
  const inner = globalThis.fetch;
  let release: () => void = () => undefined;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
    if ((init?.method ?? 'GET').toUpperCase() === method && url.includes(fragment)) {
      await gate;
    }
    return inner(input, init);
  });
  return release;
}

/** Everything the mutation cache holds, as one string. */
function mutationCacheText(queryClient: QueryClient): string {
  return JSON.stringify(queryClient.getMutationCache().getAll().map((mutation) => ({ state: mutation.state, variables: mutation.state.variables })));
}

async function openMenu(user: ReturnType<typeof userEvent.setup>, email: string) {
  await user.click(await screen.findByRole('button', { name: `Actions for ${email}` }));
  return screen.findByRole('menu');
}

describe('/settings sub-navigation', () => {
  it('lists General, Users, API tokens, Edition and Licences for an admin and marks the current page', async () => {
    stubFetch({ ...ME, ...STATUS, 'GET /api/v1/users': { status: 200, body: USERS } });
    renderApp('/settings/users');
    const nav = await screen.findByRole('navigation', { name: strings.settingsNav.label });
    const links = within(nav).getAllByRole('link');
    expect(links.map((link) => link.textContent)).toEqual([strings.settingsNav.general, strings.settingsNav.users, strings.settingsNav.tokens, strings.settingsNav.edition, strings.settingsNav.licences]);
    expect(within(nav).getByRole('link', { name: strings.settingsNav.users }).getAttribute('aria-current')).toBe('page');
    expect(within(nav).getByRole('link', { name: strings.settingsNav.general }).getAttribute('href')).toBe('/settings');
  });
});

describe('/settings/users', () => {
  it('shows the loading rows while the list is held', async () => {
    stubFetch({ ...ME, ...STATUS, 'GET /api/v1/users': { status: 200, body: USERS } });
    const release = holdFetch('/api/v1/users');
    renderApp('/settings/users');
    expect(await screen.findByRole('heading', { level: 1, name: strings.users.title })).toBeTruthy();
    expect(await screen.findByRole('status')).toBeTruthy();
    expect(document.querySelector('tbody[aria-busy="true"]')).toBeTruthy();
    release();
    expect(await screen.findByText(TECH.email)).toBeTruthy();
    expect(document.querySelector('tbody[aria-busy="true"]')).toBeNull();
  });

  it('lists every user with role and state as icon plus word, and marks the signed-in admin', async () => {
    stubFetch({ ...ME, ...STATUS, 'GET /api/v1/users': { status: 200, body: USERS } });
    renderApp('/settings/users');
    const table = await screen.findByRole('table', { name: strings.users.tableCaption });
    await within(table).findByText(SELF.email);
    expect(screen.getByText('4 users')).toBeTruthy();
    const row = (email: string) => within(table).getByText(email).closest('tr') as HTMLElement;
    expect(within(row(SELF.email)).getByText(strings.users.you)).toBeTruthy();
    // Long addresses are cut by CSS only: the text node and the title keep the whole address.
    const email = within(row(TECH.email)).getByText(TECH.email);
    expect(email.getAttribute('title')).toBe(TECH.email);
    expect(email.className).toContain('co-user-cell__email');
    expect(within(row(SELF.email)).getByText(strings.users.roles.admin)).toBeTruthy();
    expect(within(row(TECH.email)).getByText(strings.users.roles.technician)).toBeTruthy();
    expect(within(row(TECH.email)).getByText(strings.users.states.active)).toBeTruthy();
    expect(within(row(OFF.email)).getByText(strings.users.states.disabled)).toBeTruthy();
    expect(within(row(LOCKED.email)).getByText(/^Locked until /)).toBeTruthy();
    // Every state badge carries an icon next to its word.
    for (const badge of Array.from(table.querySelectorAll('.co-badge'))) {
      expect(badge.querySelector('svg')).toBeTruthy();
    }
    expect(within(row(TECH.email)).queryByText(strings.users.you)).toBeNull();
  });

  it('designs the empty list with the Add user action', async () => {
    stubFetch({ ...ME, ...STATUS, 'GET /api/v1/users': { status: 200, body: { items: [], next_cursor: null } } });
    renderApp('/settings/users');
    expect(await screen.findByRole('heading', { level: 3, name: strings.users.emptyTitle })).toBeTruthy();
    expect(within(document.querySelector('.co-empty') as HTMLElement).getByRole('button', { name: strings.users.add })).toBeTruthy();
  });

  it('shows the load error with the request id and retries', async () => {
    const user = userEvent.setup();
    let attempts = 0;
    stubFetch({
      ...ME,
      ...STATUS,
      'GET /api/v1/users': () => {
        attempts += 1;
        return attempts === 1 ? { ...problem(500, 'Internal Server Error', 'The database did not answer in time.', { request_id: 'req-users-500' }) } : { status: 200, body: USERS };
      },
    });
    renderApp('/settings/users');
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('The database did not answer in time.');
    expect(alert.textContent).toContain('req-users-500');
    await user.click(within(alert).getByRole('button', { name: strings.states.retry }));
    expect(await screen.findByText(TECH.email)).toBeTruthy();
  });

  it('maps a 403 from the API to the Admins only state', async () => {
    stubFetch({ ...ME, ...STATUS, 'GET /api/v1/users': problem(403, 'Forbidden', 'Admins only.') });
    renderApp('/settings/users');
    expect(await screen.findByRole('heading', { level: 2, name: strings.adminOnly.title })).toBeTruthy();
    expect(screen.getByText(strings.adminOnly.usersLead)).toBeTruthy();
    expect(screen.getByRole('link', { name: strings.adminOnly.back }).getAttribute('href')).toBe('/');
    expect(screen.queryByRole('table')).toBeNull();
  });

  it('shows Admins only to a technician without asking the API, with only Edition and Licences in Settings', async () => {
    const { calls } = stubFetch({ 'GET /api/v1/auth/me': { status: 200, body: TECHNICIAN }, ...STATUS });
    renderApp('/settings/users');
    expect(await screen.findByRole('heading', { level: 2, name: strings.adminOnly.title })).toBeTruthy();
    const nav = screen.getByRole('navigation', { name: strings.settingsNav.label });
    expect(within(nav).getAllByRole('link').map((link) => link.textContent)).toEqual([strings.settingsNav.edition, strings.settingsNav.licences]);
    // The technician's Settings entry opens on Edition.
    const primary = screen.getAllByRole('navigation', { name: strings.nav.primary })[0] as HTMLElement;
    expect(within(primary).getByRole('link', { name: strings.nav.settings }).getAttribute('href')).toBe('/settings/edition');
    expect(calls.some((call) => call.url.includes('/api/v1/users'))).toBe(false);
  });

  it('adds a user: checks locally, shows a taken address and a weak password from the API as text, then saves', async () => {
    const user = userEvent.setup();
    let attempt = 0;
    const { calls } = stubFetch({
      ...ME,
      ...STATUS,
      'GET /api/v1/users': { status: 200, body: USERS },
      'POST /api/v1/users': () => {
        attempt += 1;
        if (attempt === 1) {
          return problem(409, 'E-mail address taken');
        }
        if (attempt === 2) {
          return problem(422, 'Invalid request', 'One or more fields are invalid.', { errors: [{ field: 'body.password', message: 'String should have at least 12 characters' }] });
        }
        return { status: 201, body: makeUser({ id: 'u1000000-0000-4000-8000-000000000009', email: 'new.tech@example.com' }) };
      },
    });
    renderApp('/settings/users');
    await screen.findByText(TECH.email);
    await user.click(screen.getAllByRole('button', { name: strings.users.add })[0] as HTMLElement);
    const dialog = await screen.findByRole('dialog', { name: strings.users.addTitle });
    // The lead promises only what exists: an admin sets a new password; there
    // is no self-service change.
    expect(within(dialog).getByText('The person signs in with this address and password. An admin can set a new password later from this list.')).toBeTruthy();
    expect(within(dialog).queryByText(/can change the password/)).toBeNull();
    expect(document.activeElement).toBe(within(dialog).getByLabelText(strings.users.email));
    // Technician is the default role.
    expect(within(dialog).getByRole('radio', { name: new RegExp(strings.users.roles.technician) }).getAttribute('aria-checked')).toBe('true');
    await user.click(within(dialog).getByRole('button', { name: strings.users.create }));
    expect(within(dialog).getByText(strings.users.emailRequired)).toBeTruthy();
    expect(within(dialog).getByText(strings.users.passwordShort)).toBeTruthy();
    expect(calls.filter((call) => call.method === 'POST')).toHaveLength(0);

    await fillText(user, within(dialog).getByLabelText(strings.users.email), TECH.email);
    await fillText(user, within(dialog).getByLabelText(strings.users.initialPassword), PW_INITIAL);
    await user.click(within(dialog).getByRole('button', { name: strings.users.create }));
    expect(await within(dialog).findByText(strings.users.emailTaken)).toBeTruthy();

    await user.clear(within(dialog).getByLabelText(strings.users.email));
    await fillText(user, within(dialog).getByLabelText(strings.users.email), 'new.tech@example.com');
    await user.click(within(dialog).getByRole('button', { name: strings.users.create }));
    expect(await within(dialog).findByText('String should have at least 12 characters')).toBeTruthy();

    await user.click(within(dialog).getByRole('button', { name: strings.users.create }));
    await waitFor(() => expect(screen.queryByRole('dialog', { name: strings.users.addTitle })).toBeNull());
    const post = calls.filter((call) => call.method === 'POST').pop();
    expect(JSON.parse(String(post?.init?.body))).toEqual({ email: 'new.tech@example.com', role: 'technician', password: PW_INITIAL });
    expect(new Headers(post?.init?.headers).get('X-CSRF-Token')).toBe(ADMIN.csrf_token);
    expect((await screen.findByText(strings.users.created)).closest('.co-toast--success')).toBeTruthy();
  });

  it('never offers the signed-in admin a way to demote, disable or delete themselves', async () => {
    const user = userEvent.setup();
    stubFetch({ ...ME, ...STATUS, 'GET /api/v1/users': { status: 200, body: USERS } });
    renderApp('/settings/users');
    const menu = await openMenu(user, SELF.email);
    expect(within(menu).getByRole('menuitem', { name: strings.users.makeTechnician }).getAttribute('aria-disabled')).toBe('true');
    expect(within(menu).getByRole('menuitem', { name: strings.users.disable }).getAttribute('aria-disabled')).toBe('true');
    expect(within(menu).getByRole('menuitem', { name: strings.users.delete }).getAttribute('aria-disabled')).toBe('true');
    expect(within(menu).getByRole('menuitem', { name: strings.users.setPassword }).getAttribute('aria-disabled')).toBeNull();
  });

  it('disables with a confirm, shows the server refusal as its sentence, and enables at once', async () => {
    const user = userEvent.setup();
    let refuse = true;
    const { calls } = stubFetch({
      ...ME,
      ...STATUS,
      'GET /api/v1/users': { status: 200, body: USERS },
      [`PATCH /api/v1/users/${TECH.id}`]: () => (refuse ? problem(409, 'Last admin', 'At least one enabled admin account must remain.') : { status: 200, body: { ...TECH, disabled: true, active_tokens: [] } }),
      [`PATCH /api/v1/users/${OFF.id}`]: { status: 200, body: { ...OFF, disabled: false, active_tokens: [] } },
    });
    renderApp('/settings/users');
    await user.click(within(await openMenu(user, TECH.email)).getByRole('menuitem', { name: strings.users.disable }));
    const confirm = await screen.findByRole('dialog', { name: `Disable ${TECH.email}?` });
    await user.click(within(confirm).getByRole('button', { name: strings.users.disableConfirm }));
    expect(await within(confirm).findByText('At least one enabled admin account must remain.')).toBeTruthy();
    refuse = false;
    await user.click(within(confirm).getByRole('button', { name: strings.users.disableConfirm }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(JSON.parse(String(calls.filter((call) => call.method === 'PATCH').pop()?.init?.body))).toEqual({ disabled: true });

    await user.click(within(await openMenu(user, OFF.email)).getByRole('menuitem', { name: strings.users.enable }));
    await waitFor(() => expect(calls.some((call) => call.method === 'PATCH' && call.url.endsWith(OFF.id))).toBe(true));
    expect(JSON.parse(String(calls.find((call) => call.url.endsWith(OFF.id))?.init?.body))).toEqual({ disabled: false });
    expect((await screen.findByText(strings.users.enabled)).closest('.co-toast--success')).toBeTruthy();
  });

  it('changes the role after a confirm', async () => {
    const user = userEvent.setup();
    const { calls } = stubFetch({ ...ME, ...STATUS, 'GET /api/v1/users': { status: 200, body: USERS }, [`PATCH /api/v1/users/${TECH.id}`]: { status: 200, body: { ...TECH, role: 'admin', active_tokens: [] } } });
    renderApp('/settings/users');
    await user.click(within(await openMenu(user, TECH.email)).getByRole('menuitem', { name: strings.users.makeAdmin }));
    const confirm = await screen.findByRole('dialog', { name: `Change the role of ${TECH.email}?` });
    expect(within(confirm).getByText(strings.users.roleToAdminLead)).toBeTruthy();
    await user.click(within(confirm).getByRole('button', { name: strings.users.roleConfirm }));
    await waitFor(() => expect(calls.some((call) => call.method === 'PATCH')).toBe(true));
    expect(JSON.parse(String(calls.find((call) => call.method === 'PATCH')?.init?.body))).toEqual({ role: 'admin' });
    expect((await screen.findByText(strings.users.roleChanged)).closest('.co-toast--success')).toBeTruthy();
  });

  it('sets a new password: refuses a short one locally, sends a good one', async () => {
    const user = userEvent.setup();
    const { calls } = stubFetch({ ...ME, ...STATUS, 'GET /api/v1/users': { status: 200, body: USERS }, [`PATCH /api/v1/users/${LOCKED.id}`]: { status: 200, body: { ...LOCKED, locked_until: null, active_tokens: [] } } });
    renderApp('/settings/users');
    await user.click(within(await openMenu(user, LOCKED.email)).getByRole('menuitem', { name: strings.users.setPassword }));
    const dialog = await screen.findByRole('dialog', { name: `Set a new password for ${LOCKED.email}` });
    const field = within(dialog).getByLabelText(strings.users.newPassword) as HTMLInputElement;
    expect(field.type).toBe('password');
    await fillText(user, field, PW_SHORT);
    await user.click(within(dialog).getByRole('button', { name: strings.users.passwordSave }));
    expect(within(dialog).getByText(strings.users.passwordShort)).toBeTruthy();
    expect(calls.filter((call) => call.method === 'PATCH')).toHaveLength(0);
    await fillText(user, field, PW_TAIL);
    await user.click(within(dialog).getByRole('button', { name: strings.users.passwordSave }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(JSON.parse(String(calls.find((call) => call.method === 'PATCH')?.init?.body))).toEqual({ password: PW_SHORT + PW_TAIL });
  });

  it('deletes after a danger confirm', async () => {
    const user = userEvent.setup();
    const { calls } = stubFetch({ ...ME, ...STATUS, 'GET /api/v1/users': { status: 200, body: USERS }, [`DELETE /api/v1/users/${OFF.id}`]: { status: 200, body: { active_tokens: [] } } });
    renderApp('/settings/users');
    await user.click(within(await openMenu(user, OFF.email)).getByRole('menuitem', { name: strings.users.delete }));
    const confirm = await screen.findByRole('dialog', { name: `Delete ${OFF.email}?` });
    expect(confirm.className).toContain('co-dialog--danger');
    await user.click(within(confirm).getByRole('button', { name: strings.common.delete }));
    await waitFor(() => expect(calls.some((call) => call.method === 'DELETE' && call.url.endsWith(OFF.id))).toBe(true));
    expect((await screen.findByText(strings.users.deleted)).closest('.co-toast--success')).toBeTruthy();
  });

  it('says nothing extra after a disable or delete that leaves no active token (active_tokens is empty)', async () => {
    const user = userEvent.setup();
    stubFetch({
      ...ME,
      ...STATUS,
      'GET /api/v1/users': { status: 200, body: USERS },
      [`PATCH /api/v1/users/${TECH.id}`]: { status: 200, body: { ...TECH, disabled: true, active_tokens: [] } },
      [`DELETE /api/v1/users/${OFF.id}`]: { status: 200, body: { active_tokens: [] } },
    });
    renderApp('/settings/users');
    await user.click(within(await openMenu(user, TECH.email)).getByRole('menuitem', { name: strings.users.disable }));
    await user.click(within(await screen.findByRole('dialog', { name: `Disable ${TECH.email}?` })).getByRole('button', { name: strings.users.disableConfirm }));
    expect((await screen.findByText(strings.users.disabled)).closest('.co-toast--success')).toBeTruthy();
    await user.click(within(await openMenu(user, OFF.email)).getByRole('menuitem', { name: strings.users.delete }));
    await user.click(within(await screen.findByRole('dialog', { name: `Delete ${OFF.email}?` })).getByRole('button', { name: strings.common.delete }));
    expect((await screen.findByText(strings.users.deleted)).closest('.co-toast--success')).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(screen.queryByText(strings.users.tokensLeftLink)).toBeNull();
    expect(screen.queryByText(/API tokens? made by this user/)).toBeNull();
  });

  it('after a disable, names the one token the user made that still works, with the way to API tokens', async () => {
    const user = userEvent.setup();
    stubFetch({
      ...ME,
      ...STATUS,
      'GET /api/v1/users': { status: 200, body: USERS },
      'GET /api/v1/tokens': { status: 200, body: TOKENS },
      [`PATCH /api/v1/users/${TECH.id}`]: { status: 200, body: { ...TECH, disabled: true, active_tokens: [{ id: READ_TOKEN.id, label: READ_TOKEN.label, scope: READ_TOKEN.scope }] } },
    });
    renderApp('/settings/users');
    await user.click(within(await openMenu(user, TECH.email)).getByRole('menuitem', { name: strings.users.disable }));
    const confirm = await screen.findByRole('dialog', { name: `Disable ${TECH.email}?` });
    expect(within(confirm).getByText(strings.users.disableLead)).toBeTruthy();
    await user.click(within(confirm).getByRole('button', { name: strings.users.disableConfirm }));
    const result = await screen.findByRole('dialog', { name: strings.users.disabled });
    expect(within(result).getByText(`${TECH.email} can no longer sign in.`)).toBeTruthy();
    expect(within(result).getByText(strings.users.tokensLeftOne)).toBeTruthy();
    const list = within(result).getByRole('list', { name: strings.users.tokensLeftList });
    // Each token shows its label and its scope as the house badge.
    const [only] = within(list).getAllByRole('listitem');
    expect(only?.querySelector('.co-tokensleft__label')?.textContent).toBe(READ_TOKEN.label);
    expect(only?.querySelector('.co-kind')?.textContent).toBe(strings.tokens.scopes.read);
    expect(within(list).getAllByRole('listitem')).toHaveLength(1);
    // The dialog is the result: no toast on top of it.
    expect(document.querySelector('.co-toast--success')).toBeNull();
    const link = within(result).getByRole('link', { name: strings.users.tokensLeftLink });
    expect(link.getAttribute('href')).toBe('/settings/tokens');
    await user.click(link);
    expect(await screen.findByRole('heading', { level: 1, name: strings.tokens.title })).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('after a delete, counts several tokens that still work and lists every label as text with its scope', async () => {
    const user = userEvent.setup();
    const labels = ['Veeam post-job script', 'Grafana dashboard', '<b>Nightly export</b>'];
    const scopes = ['ingest', 'read', 'ingest'] as const;
    stubFetch({
      ...ME,
      ...STATUS,
      'GET /api/v1/users': { status: 200, body: USERS },
      [`DELETE /api/v1/users/${OFF.id}`]: { status: 200, body: { active_tokens: labels.map((label, index) => ({ id: `t-${index}`, label, scope: scopes[index] })) } },
    });
    renderApp('/settings/users');
    await user.click(within(await openMenu(user, OFF.email)).getByRole('menuitem', { name: strings.users.delete }));
    await user.click(within(await screen.findByRole('dialog', { name: `Delete ${OFF.email}?` })).getByRole('button', { name: strings.common.delete }));
    const result = await screen.findByRole('dialog', { name: strings.users.deleted });
    expect(within(result).getByText(`${OFF.email} and its sessions are removed.`)).toBeTruthy();
    expect(within(result).getByText('3 API tokens made by this user are still active')).toBeTruthy();
    expect(within(result).getByText(strings.users.tokensLeftLead)).toBeTruthy();
    const list = within(result).getByRole('list', { name: strings.users.tokensLeftList });
    const items = within(list).getAllByRole('listitem');
    expect(items.map((item) => item.querySelector('.co-tokensleft__label')?.textContent)).toEqual(labels);
    expect(items.map((item) => item.querySelector('.co-kind')?.textContent)).toEqual(scopes.map((scope) => strings.tokens.scopes[scope]));
    expect(result.querySelector('b')).toBeNull();
    expect(within(result).getByRole('link', { name: strings.users.tokensLeftLink }).getAttribute('href')).toBe('/settings/tokens');
    // Focus starts on Close, so Enter does not leave the page by surprise.
    const close = within(result.querySelector('.co-dialog__footer') as HTMLElement).getByRole('button', { name: strings.common.close });
    expect(document.activeElement).toBe(close);
    await user.click(close);
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(screen.getByRole('heading', { level: 1, name: strings.users.title })).toBeTruthy();
  });

  it('renders a hostile address as text', async () => {
    const hostile = makeUser({ id: 'u1000000-0000-4000-8000-000000000066', email: '<img src=x onerror=alert(1)>@example.com' });
    stubFetch({ ...ME, ...STATUS, 'GET /api/v1/users': { status: 200, body: { items: [hostile], next_cursor: null } } });
    renderApp('/settings/users');
    expect(await screen.findByText(hostile.email)).toBeTruthy();
    expect(document.querySelector('img[onerror]')).toBeNull();
  });
});

describe('/settings/users secrets', () => {
  it('keeps the initial password out of the mutation cache after Add user closes', async () => {
    const user = userEvent.setup();
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    const created = makeUser({ id: 'u1000000-0000-4000-8000-000000000010', email: 'new.tech@example.com' });
    stubFetch({ ...ME, ...STATUS, 'GET /api/v1/users': { status: 200, body: USERS }, 'POST /api/v1/users': { status: 201, body: created } });
    renderApp('/settings/users', undefined, queryClient);
    await screen.findByText(TECH.email);
    await user.click(screen.getAllByRole('button', { name: strings.users.add })[0] as HTMLElement);
    const dialog = await screen.findByRole('dialog', { name: strings.users.addTitle });
    await fillText(user, within(dialog).getByLabelText(strings.users.email), created.email);
    await fillText(user, within(dialog).getByLabelText(strings.users.initialPassword), PW_INITIAL);
    await user.click(within(dialog).getByRole('button', { name: strings.users.create }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(mutationCacheText(queryClient)).not.toContain(PW_INITIAL);
    expect(JSON.stringify(queryClient.getQueryCache().getAll().map((query) => query.state.data))).not.toContain(PW_INITIAL);
  });

  it('keeps a new password out of the mutation cache after Set a new password closes', async () => {
    const user = userEvent.setup();
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    stubFetch({ ...ME, ...STATUS, 'GET /api/v1/users': { status: 200, body: USERS }, [`PATCH /api/v1/users/${TECH.id}`]: { status: 200, body: TECH } });
    renderApp('/settings/users', undefined, queryClient);
    await user.click(within(await openMenu(user, TECH.email)).getByRole('menuitem', { name: strings.users.setPassword }));
    const dialog = await screen.findByRole('dialog', { name: `Set a new password for ${TECH.email}` });
    await fillText(user, within(dialog).getByLabelText(strings.users.newPassword), PW_INITIAL);
    await user.click(within(dialog).getByRole('button', { name: strings.users.passwordSave }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(mutationCacheText(queryClient)).not.toContain(PW_INITIAL);
    expect(JSON.stringify(queryClient.getQueryCache().getAll().map((query) => query.state.data))).not.toContain(PW_INITIAL);
  });

  it('cannot be closed while Add user is in flight', async () => {
    const user = userEvent.setup();
    stubFetch({ ...ME, ...STATUS, 'GET /api/v1/users': { status: 200, body: USERS }, 'POST /api/v1/users': { status: 201, body: makeUser({ id: 'u1000000-0000-4000-8000-000000000011', email: 'held@example.com' }) } });
    const release = holdRequest('POST', '/api/v1/users');
    renderApp('/settings/users');
    await screen.findByText(TECH.email);
    await user.click(screen.getAllByRole('button', { name: strings.users.add })[0] as HTMLElement);
    const dialog = await screen.findByRole('dialog', { name: strings.users.addTitle });
    await fillText(user, within(dialog).getByLabelText(strings.users.email), 'held@example.com');
    await fillText(user, within(dialog).getByLabelText(strings.users.initialPassword), PW_INITIAL);
    await user.click(within(dialog).getByRole('button', { name: strings.users.create }));
    await user.keyboard('{Escape}');
    expect(screen.getByRole('dialog', { name: strings.users.addTitle })).toBeTruthy();
    expect((within(dialog).getByRole('button', { name: strings.dialog.close }) as HTMLButtonElement).disabled).toBe(true);
    release();
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });
});

describe('/settings/tokens', () => {
  const ROUTES = { ...ME, ...STATUS, 'GET /api/v1/tokens': { status: 200, body: TOKENS }, 'GET /api/v1/users': { status: 200, body: USERS } };

  it('shows the loading rows while the list is held', async () => {
    stubFetch(ROUTES);
    const release = holdFetch('/api/v1/tokens');
    renderApp('/settings/tokens');
    expect(await screen.findByRole('heading', { level: 1, name: strings.tokens.title })).toBeTruthy();
    await waitFor(() => expect(document.querySelector('tbody[aria-busy="true"]')).toBeTruthy());
    release();
    expect(await screen.findByText(ACTIVE_TOKEN.label)).toBeTruthy();
  });

  it('lists every token with scope, creator, use and state; a revoked one stays listed without Revoke', async () => {
    stubFetch(ROUTES);
    renderApp('/settings/tokens');
    const table = await screen.findByRole('table', { name: strings.tokens.tableCaption });
    await within(table).findAllByText(ADMIN.email);
    expect(screen.getByText('3 tokens, 2 active')).toBeTruthy();
    const row = (label: string) => within(table).getByText(label).closest('tr') as HTMLElement;
    expect(within(row(ACTIVE_TOKEN.label)).getByText(strings.tokens.scopes.ingest)).toBeTruthy();
    expect(within(row(ACTIVE_TOKEN.label)).getByText(strings.tokens.states.active)).toBeTruthy();
    expect(within(row(ACTIVE_TOKEN.label)).getByRole('button', { name: `Revoke ${ACTIVE_TOKEN.label}` })).toBeTruthy();
    expect(within(row(READ_TOKEN.label)).getByText(strings.tokens.scopes.read)).toBeTruthy();
    expect(within(row(READ_TOKEN.label)).getByText(strings.tokens.deletedUser)).toBeTruthy();
    expect(within(row(READ_TOKEN.label)).getByText(strings.tokens.neverUsed)).toBeTruthy();
    expect(within(row(REVOKED_TOKEN.label)).getByText(strings.tokens.states.revoked)).toBeTruthy();
    expect(within(row(REVOKED_TOKEN.label)).queryByRole('button', { name: /Revoke/ })).toBeNull();
  });

  it('designs the empty list with the New token action', async () => {
    stubFetch({ ...ROUTES, 'GET /api/v1/tokens': { status: 200, body: { items: [], next_cursor: null } } });
    renderApp('/settings/tokens');
    expect(await screen.findByRole('heading', { level: 3, name: strings.tokens.emptyTitle })).toBeTruthy();
    expect(within(document.querySelector('.co-empty') as HTMLElement).getByRole('button', { name: strings.tokens.new })).toBeTruthy();
  });

  it('shows the load error with the request id and retries', async () => {
    const user = userEvent.setup();
    let attempts = 0;
    stubFetch({
      ...ROUTES,
      'GET /api/v1/tokens': () => {
        attempts += 1;
        return attempts === 1 ? problem(503, 'Service Unavailable', 'The database is restarting.', { request_id: 'req-tokens-503' }) : { status: 200, body: TOKENS };
      },
    });
    renderApp('/settings/tokens');
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('req-tokens-503');
    await user.click(within(alert).getByRole('button', { name: strings.states.retry }));
    expect(await screen.findByText(ACTIVE_TOKEN.label)).toBeTruthy();
  });

  it('maps a 403 from the API to the Admins only state', async () => {
    stubFetch({ ...ROUTES, 'GET /api/v1/tokens': problem(403, 'Forbidden') });
    renderApp('/settings/tokens');
    expect(await screen.findByRole('heading', { level: 2, name: strings.adminOnly.title })).toBeTruthy();
    expect(screen.getByText(strings.adminOnly.tokensLead)).toBeTruthy();
  });

  it('shows Admins only to a technician without asking the API', async () => {
    const { calls } = stubFetch({ 'GET /api/v1/auth/me': { status: 200, body: TECHNICIAN }, ...STATUS });
    renderApp('/settings/tokens');
    expect(await screen.findByRole('heading', { level: 2, name: strings.adminOnly.title })).toBeTruthy();
    expect(screen.queryByRole('button', { name: strings.tokens.new })).toBeNull();
    expect(calls.some((call) => call.url.includes('/api/v1/tokens'))).toBe(false);
  });

  it('creates a token, shows the value once, and keeps it out of every cache, the address and storage', async () => {
    const user = userEvent.setup();
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    const log = vi.spyOn(console, 'log');
    const row = makeToken({ id: 't1000000-0000-4000-8000-000000000009', label: 'Nightly read', scope: 'read', last_used_at: null });
    let listed = TOKENS;
    const { calls } = stubFetch({
      ...ROUTES,
      'GET /api/v1/tokens': () => ({ status: 200, body: listed }),
      'POST /api/v1/tokens': () => {
        listed = { items: [...TOKENS.items, row], next_cursor: null };
        return { status: 201, body: { ...row, token: FAKE_VALUE } };
      },
    });
    const { router } = renderApp('/settings/tokens', undefined, queryClient);
    await screen.findByText(ACTIVE_TOKEN.label);
    await user.click(screen.getAllByRole('button', { name: strings.tokens.new })[0] as HTMLElement);
    const dialog = await screen.findByRole('dialog', { name: strings.tokens.newTitle });
    await user.click(within(dialog).getByRole('button', { name: strings.tokens.create }));
    expect(within(dialog).getByText(strings.tokens.labelRequired)).toBeTruthy();
    await fillText(user, within(dialog).getByLabelText(strings.tokens.label), 'Nightly read');
    await user.click(within(dialog).getByRole('radio', { name: new RegExp(strings.tokens.scopes.read) }));
    await user.click(within(dialog).getByRole('button', { name: strings.tokens.create }));

    const reveal = await screen.findByRole('dialog', { name: strings.tokens.revealTitle });
    expect(within(reveal).getByText(strings.tokens.shownOnce)).toBeTruthy();
    const value = within(reveal).getByLabelText(strings.tokens.value) as HTMLInputElement;
    expect(value.value).toBe(FAKE_VALUE);
    expect(value.className).toContain('mono');
    expect(JSON.parse(String(calls.find((call) => call.method === 'POST')?.init?.body))).toEqual({ label: 'Nightly read', scope: 'read' });
    // While the panel is open the value is on screen, and still in no cache.
    const cached = () => JSON.stringify([queryClient.getQueryCache().getAll().map((query) => query.state.data), queryClient.getMutationCache().getAll().map((mutation) => mutation.state.data)]);
    await waitFor(() => expect(cached()).toContain('Nightly read'));
    expect(cached()).not.toContain(FAKE_VALUE);

    await user.click(within(reveal).getByRole('button', { name: strings.tokens.done }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(document.body.innerHTML).not.toContain(FAKE_VALUE);
    expect(cached()).not.toContain(FAKE_VALUE);
    expect(router.state.location.href).not.toContain(FAKE_VALUE);
    expect(JSON.stringify({ ...window.localStorage })).not.toContain(FAKE_VALUE);
    expect(JSON.stringify({ ...window.sessionStorage })).not.toContain(FAKE_VALUE);
    expect(log.mock.calls.flat().join(' ')).not.toContain(FAKE_VALUE);
    // The list was refreshed and shows the new row without the value.
    const table = screen.getByRole('table', { name: strings.tokens.tableCaption });
    expect(await within(table).findByText('Nightly read')).toBeTruthy();
    log.mockRestore();
  });

  it('cannot be closed while a create is in flight, and drops an answer that arrives after a forced close', async () => {
    const user = userEvent.setup();
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    const row = makeToken({ id: 't1000000-0000-4000-8000-000000000010', label: 'Held token', scope: 'read', last_used_at: null });
    let answered = false;
    stubFetch({
      ...ROUTES,
      'POST /api/v1/tokens': () => {
        answered = true;
        return { status: 201, body: { ...row, token: FAKE_VALUE } };
      },
    });
    const release = holdRequest('POST', '/api/v1/tokens');
    const { router } = renderApp('/settings/tokens', undefined, queryClient);
    await screen.findByText(ACTIVE_TOKEN.label);
    await user.click(screen.getAllByRole('button', { name: strings.tokens.new })[0] as HTMLElement);
    const dialog = await screen.findByRole('dialog', { name: strings.tokens.newTitle });
    await fillText(user, within(dialog).getByLabelText(strings.tokens.label), 'Held token');
    await user.click(within(dialog).getByRole('button', { name: strings.tokens.create }));
    // In flight: Escape, the X and the overlay leave it open; the X is disabled.
    await waitFor(() => expect(dialog.getAttribute('aria-busy')).toBe('true'));
    await user.keyboard('{Escape}');
    expect(screen.getByRole('dialog', { name: strings.tokens.newTitle })).toBeTruthy();
    const closeButton = within(dialog).getByRole('button', { name: strings.dialog.close }) as HTMLButtonElement;
    expect(closeButton.disabled).toBe(true);
    await user.click(closeButton);
    expect(screen.getByRole('dialog', { name: strings.tokens.newTitle })).toBeTruthy();
    await user.click(document.querySelector('.co-dialog__overlay') as HTMLElement);
    expect(screen.getByRole('dialog', { name: strings.tokens.newTitle })).toBeTruthy();

    // A forced close (the page is left) while the POST is still out.
    await router.navigate({ to: '/settings/users' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await router.navigate({ to: '/settings/tokens' });
    await screen.findByText(ACTIVE_TOKEN.label);
    await user.click(screen.getAllByRole('button', { name: strings.tokens.new })[0] as HTMLElement);
    const reopened = await screen.findByRole('dialog', { name: strings.tokens.newTitle });
    expect((within(reopened).getByLabelText(strings.tokens.label) as HTMLInputElement).value).toBe('');
    // The late answer arrives: it is dropped, the form stays empty, no value anywhere.
    release();
    await waitFor(() => expect(answered).toBe(true));
    await waitFor(() => expect(queryClient.isFetching()).toBe(0));
    expect(screen.getByRole('dialog', { name: strings.tokens.newTitle })).toBeTruthy();
    expect(screen.queryByTestId('token-reveal')).toBeNull();
    expect(document.body.innerHTML).not.toContain(FAKE_VALUE);
    expect(JSON.stringify(queryClient.getQueryCache().getAll().map((query) => query.state.data))).not.toContain(FAKE_VALUE);
    expect(mutationCacheText(queryClient)).not.toContain(FAKE_VALUE);
    expect(JSON.stringify([{ ...window.localStorage }, { ...window.sessionStorage }])).not.toContain(FAKE_VALUE);
  });

  it('drops a create answer that arrives after the dialog was closed from outside, so a reopen shows the empty form', async () => {
    // The page cannot close it while busy; this closes it through its open prop, the one way left.
    const user = userEvent.setup();
    let answered = false;
    stubFetch({
      'POST /api/v1/tokens': () => {
        answered = true;
        return { status: 201, body: { ...makeToken({ label: 'Late token' }), token: FAKE_VALUE } };
      },
    });
    const release = holdRequest('POST', '/api/v1/tokens');
    const onOpenChange = vi.fn();
    const view = renderWithProviders(<TokenDialog open onOpenChange={onOpenChange} />);
    const dialog = await screen.findByRole('dialog', { name: strings.tokens.newTitle });
    await fillText(user, within(dialog).getByLabelText(strings.tokens.label), 'Late token');
    await user.click(within(dialog).getByRole('button', { name: strings.tokens.create }));
    view.rerender(<TokenDialog open={false} onOpenChange={onOpenChange} />);
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    release();
    await waitFor(() => expect(answered).toBe(true));
    // The check is for an absence (no reveal), which has no state to wait on: give the answered
    // request a moment to run its continuation, then reopen.
    await new Promise((resolve) => setTimeout(resolve, 50));
    view.rerender(<TokenDialog open onOpenChange={onOpenChange} />);
    const reopened = await screen.findByRole('dialog', { name: strings.tokens.newTitle });
    expect((within(reopened).getByLabelText(strings.tokens.label) as HTMLInputElement).value).toBe('');
    expect(screen.queryByTestId('token-reveal')).toBeNull();
    expect(document.body.innerHTML).not.toContain(FAKE_VALUE);
  });

  it('revokes after a danger confirm and shows a refusal as its sentence', async () => {
    const user = userEvent.setup();
    let refuse = true;
    const { calls } = stubFetch({
      ...ROUTES,
      [`DELETE /api/v1/tokens/${ACTIVE_TOKEN.id}`]: () => (refuse ? problem(404, 'Token not found') : { status: 204 }),
    });
    renderApp('/settings/tokens');
    await user.click(await screen.findByRole('button', { name: `Revoke ${ACTIVE_TOKEN.label}` }));
    const confirm = await screen.findByRole('dialog', { name: `Revoke ${ACTIVE_TOKEN.label}?` });
    expect(confirm.className).toContain('co-dialog--danger');
    await user.click(within(confirm).getByRole('button', { name: strings.tokens.revokeConfirm }));
    expect(await within(confirm).findByText('Token not found')).toBeTruthy();
    refuse = false;
    await user.click(within(confirm).getByRole('button', { name: strings.tokens.revokeConfirm }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(calls.filter((call) => call.method === 'DELETE')).toHaveLength(2);
    expect((await screen.findByText(strings.tokens.revoked)).closest('.co-toast--success')).toBeTruthy();
  });
});
