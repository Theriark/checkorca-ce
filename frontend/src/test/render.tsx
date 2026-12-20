/* Test helpers: providers, a memory-history app, and a fetch stub that
   answers the auth routes. */
import type { QueryClient } from '@tanstack/react-query';
import { RouterProvider, createMemoryHistory } from '@tanstack/react-router';
import { cleanup, render, screen, type RenderOptions } from '@testing-library/react';
import type { ReactElement } from 'react';
import { vi } from 'vitest';

import type { Me } from '../api/auth';
import { setCsrfToken } from '../api/client';
import type { ModuleLoader } from '../plugins/extensions';
import type { FrontendPlugin } from '../plugins/index';
import { createAppRouter } from '../router';
import { Providers } from './Providers';
import { makeStatus } from './fixtures';

export function renderWithProviders(ui: ReactElement, options?: RenderOptions) {
  return render(ui, { wrapper: Providers, ...options });
}

/** The whole app at a path, with a memory history. Pass a QueryClient to
 *  inspect its caches afterwards, and a module loader for the pages of
 *  server plugins (src/test/extensionPlugin.ts). */
export function renderApp(path: string, plugins?: readonly FrontendPlugin[], queryClient?: QueryClient, loadModule?: ModuleLoader) {
  const history = createMemoryHistory({ initialEntries: [path] });
  const router = createAppRouter(history);
  const view = render(
    <Providers plugins={plugins} queryClient={queryClient} loadModule={loadModule}>
      <RouterProvider router={router} />
    </Providers>,
  );
  return { ...view, router, history };
}

export type FetchAnswer =
  | { readonly status: number; readonly body?: unknown; readonly headers?: Record<string, string> }
  | ((input: string, init: RequestInit | undefined) => { readonly status: number; readonly body?: unknown; readonly headers?: Record<string, string> });

/** Stub fetch by "METHOD /api/v1/path" (query string ignored). */
export function stubFetch(routes: Record<string, FetchAnswer>) {
  const calls: { readonly method: string; readonly url: string; readonly init: RequestInit | undefined }[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
    const method = (init?.method ?? 'GET').toUpperCase();
    calls.push({ method, url, init });
    const key = `${method} ${url.split('?')[0]}`;
    const answer = routes[key];
    if (!answer) {
      return new Response(JSON.stringify({ title: 'Not Found', status: 404, detail: `No stub for ${key}` }), {
        status: 404,
        headers: { 'content-type': 'application/problem+json' },
      });
    }
    const resolved = typeof answer === 'function' ? answer(url, init) : answer;
    const headers = {
      'content-type': resolved.status >= 400 ? 'application/problem+json' : 'application/json',
      ...resolved.headers,
    };
    return new Response(resolved.status === 204 ? null : JSON.stringify(resolved.body ?? {}), {
      status: resolved.status,
      headers,
    });
  });
  vi.stubGlobal('fetch', fetchMock);
  return { fetchMock, calls };
}

/** Holds every request whose URL contains `fragment` until the returned
 *  function is called, so a loading state can be asserted. Call after
 *  stubFetch; vi.unstubAllGlobals() removes it. */
export function holdFetch(fragment: string): () => void {
  const inner = globalThis.fetch;
  let release: () => void = () => undefined;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
    if (url.includes(fragment)) {
      await gate;
    }
    return inner(input, init);
  });
  return release;
}

// Fixtures typed against the generated API schema (api/schema.d.ts): a
// renamed field in docs/openapi.json fails the typecheck here.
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
  csrf_token: 'csrf-tech',
} satisfies Me;

export const UNAUTHENTICATED = { status: 401, body: { title: 'Unauthorized', status: 401 } };

/** Fills a plain text field in one input event: focus, then paste. For tests
 *  that check what a form does with the value, not each keystroke: typing
 *  key by key re-renders the form per character, which under host load
 *  pushed whole-app tests past the 5 s test timeout (see channels.test). */
export async function fillText(user: { click: (element: Element) => Promise<void>; paste: (text: string) => Promise<void> }, field: HTMLElement, text: string) {
  await user.click(field);
  await user.paste(text);
}

/**
 * Renders the signed-in shell with an empty client list once and throws it
 * away. Call it in beforeAll of a file that renders the whole app: a worker's
 * first render of the shell, the table and the state components costs about
 * three times a later one (cold code paths), and without this the file's
 * first test paid it inside its own 5 s budget. The hook has its own timeout,
 * and nothing of the render survives: unmounted, fetch unstubbed, the CSRF
 * token and storage cleared.
 */
export async function warmUpApp() {
  stubFetch({
    'GET /api/v1/auth/me': { status: 200, body: ADMIN },
    'GET /api/v1/system/status': { status: 200, body: makeStatus() },
    'GET /api/v1/clients': { status: 200, body: { items: [], next_cursor: null } },
  });
  try {
    renderApp('/clients');
    await screen.findByRole('heading', { level: 3 }, { timeout: 15_000 });
  } finally {
    cleanup();
    vi.unstubAllGlobals();
    setCsrfToken(null);
    window.localStorage.clear();
    window.sessionStorage.clear();
  }
}
