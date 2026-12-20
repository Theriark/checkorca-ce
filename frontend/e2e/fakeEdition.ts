/* The test-only server plugin of the e2e run (C12-F): the edition answer of
   a Community Edition with no plugin, and one with a loaded plugin (a main
   page for every reader, a Settings page for admins) and a refused one; the
   ES module of each page, served under /api/v1/ext/ like a real plugin
   would; and the licence notices. It lives in e2e/ only: the product build's
   check-product-bundle.mjs fails if its names reach dist/. Plain, neutral
   names; the texts are made up. */
import type { Page } from '@playwright/test';

import type { components } from '../src/api/schema';

type EditionOut = components['schemas']['EditionOut'];
type LicenceNotice = components['schemas']['LicenceNotice'];

export const CE_EDITION = { edition: 'community', extension_api_level: 1, plugins: [] } satisfies EditionOut;

export const PLUGIN_EDITION = {
  edition: 'community',
  extension_api_level: 1,
  plugins: [
    {
      name: 'shift-notes',
      package: 'checkorca-shift-notes',
      version: '1.2.0',
      extension_api_level: 1,
      status: 'loaded',
      detail: null,
      ui_extensions: [
        { id: 'shift-notes', title: 'Shift notes', script: '/api/v1/ext/shift-notes/page.js', placement: 'main', min_role: 'technician' },
        { id: 'escalation-matrix', title: 'Escalation matrix', script: '/api/v1/ext/shift-notes/escalation.js', placement: 'settings', min_role: 'admin' },
        { id: 'shift-board', title: 'Shift board', script: '/api/v1/ext/shift-notes/board.js', placement: 'main', min_role: 'admin' },
      ],
    },
    {
      name: 'ticket-bridge',
      package: 'checkorca-ticket-bridge',
      version: '0.9.0',
      extension_api_level: 2,
      status: 'refused',
      detail: 'plugin ticket-bridge (checkorca-ticket-bridge 0.9.0) refused: it was built for extension API level 2; this is level 1; Checkorca-CE runs without it',
      ui_extensions: [{ id: 'ticket-queue', title: 'Ticket queue', script: '/api/v1/ext/ticket-bridge/queue.js', placement: 'main', min_role: 'technician' }],
    },
  ],
} satisfies EditionOut;

/** A page module: mount draws a heading and a line into the element with
 *  DOM calls only (no HTML strings) and returns its cleanup. */
function pageModule(title: string, lead: string): string {
  return `export function mount(element, context) {
  const card = document.createElement('section');
  card.className = 'co-card';
  const heading = document.createElement('h2');
  heading.className = 'co-card__title';
  heading.textContent = ${JSON.stringify(title)};
  const line = document.createElement('p');
  line.className = 'co-card__lead';
  line.textContent = ${JSON.stringify(lead)} + ' Signed in as ' + context.user.email + ' (' + context.user.role + ').';
  card.append(heading, line);
  element.append(card);
  window.__extensionMounted = (window.__extensionMounted || 0) + 1;
  return () => { window.__extensionCleaned = (window.__extensionCleaned || 0) + 1; };
}
`;
}

const LICENSE = `MIT License

Copyright (c) 2026 Theriark

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.
`;

const NOTICE = `Checkorca-CE
Copyright 2026 Theriark

This product includes software developed by third parties; their licences are
listed in THIRD_PARTY_NOTICES.
`;

const PACKAGES = ['fastapi', 'starlette', 'pydantic', 'sqlalchemy', 'asyncpg', 'alembic', 'uvicorn', 'aiosmtpd', 'croniter', 'regex', 'react', 'react-dom', '@tanstack/react-query', '@tanstack/react-router', 'lucide-react'];

// Long lines on purpose: a URL with no space must wrap inside the panel.
const THIRD_PARTY = PACKAGES.map(
  (name, index) => `${'='.repeat(78)}
${name} ${index + 1}.${index}.0
Licence: MIT
Homepage: https://example.com/projects/${name.replace(/[@/]/g, '')}/source/tree/main/a-very-long-path-without-any-space-to-wrap-on-${index}

Permission is hereby granted, free of charge, to any person obtaining a copy of
this software, to deal in the Software without restriction.
`,
).join('\n');

export const NOTICES: readonly LicenceNotice[] = [
  { name: 'LICENSE', text: LICENSE },
  { name: 'NOTICE', text: NOTICE },
  { name: 'THIRD_PARTY_NOTICES', text: THIRD_PARTY },
];

/** The edition, the plugin page scripts and the licences. */
export async function installEditionApi(page: Page, options: { readonly edition?: EditionOut; readonly notices?: readonly LicenceNotice[] } = {}) {
  const edition = options.edition ?? CE_EDITION;
  await page.route('**/api/v1/edition', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(edition) }));
  await page.route('**/api/v1/edition/licences', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(options.notices ?? NOTICES) }),
  );
  await page.route('**/api/v1/ext/shift-notes/page.js**', (route) =>
    route.fulfill({ status: 200, contentType: 'text/javascript', body: pageModule('Tonight', 'Notes the night shift leaves for the morning check.') }),
  );
  await page.route('**/api/v1/ext/shift-notes/board.js**', (route) =>
    route.fulfill({ status: 200, contentType: 'text/javascript', body: pageModule('Shift board', 'Who is on call tonight.') }),
  );
  await page.route('**/api/v1/ext/shift-notes/escalation.js**', (route) =>
    route.fulfill({ status: 200, contentType: 'text/javascript', body: pageModule('Escalation order', 'Who hears about a failed job, and when.') }),
  );
}
