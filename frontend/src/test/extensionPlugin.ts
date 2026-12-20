/* The test-only server plugin (C12-F): an edition answer with one loaded
   plugin that adds a main page for every reader and a Settings page for
   admins, and one refused plugin whose page must never show; plus a module
   loader that stands in for the browser's import() of the page scripts.
   It lives under src/test, never in the product bundle (the build's
   check-product-bundle.mjs fails on its names). */
import type { EditionOut, LicenceNotice } from '../api/edition';
import type { ModuleLoader, UiExtensionContext } from '../plugins/extensions';
import { PRODUCT_NAME } from '../strings';

export const CE_EDITION = { edition: 'community', extension_api_level: 1, plugins: [] } satisfies EditionOut;

export const SHIFT_NOTES_SCRIPT = '/api/v1/ext/shift-notes/page.js';
export const ESCALATION_SCRIPT = '/api/v1/ext/shift-notes/escalation.js';
export const REFUSED_SCRIPT = '/api/v1/ext/ticket-bridge/queue.js';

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
        { id: 'shift-notes', title: 'Shift notes', script: SHIFT_NOTES_SCRIPT, placement: 'main', min_role: 'technician' },
        { id: 'escalation-matrix', title: 'Escalation matrix', script: ESCALATION_SCRIPT, placement: 'settings', min_role: 'admin' },
      ],
    },
    {
      name: 'ticket-bridge',
      package: 'checkorca-ticket-bridge',
      version: '0.9.0',
      extension_api_level: 2,
      status: 'refused',
      detail: `plugin ticket-bridge (checkorca-ticket-bridge 0.9.0) refused: it was built for extension API level 2; this is level 1; ${PRODUCT_NAME} runs without it`,
      ui_extensions: [{ id: 'ticket-queue', title: 'Ticket queue', script: REFUSED_SCRIPT, placement: 'main', min_role: 'technician' }],
    },
  ],
} satisfies EditionOut;

/** A module loader that mounts a paragraph naming the page and the user,
 *  records each mount and cleanup, and fails for the scripts in `failing`. */
export function pageLoader(failing: readonly string[] = []) {
  const mounted: { readonly script: string; readonly context: UiExtensionContext }[] = [];
  const cleaned: string[] = [];
  const loaded: string[] = [];
  const loadModule: ModuleLoader = async (script) => {
    loaded.push(script);
    if (failing.includes(script)) {
      throw new TypeError(`Failed to fetch dynamically imported module: ${script}`);
    }
    return {
      mount(element: HTMLElement, context: UiExtensionContext) {
        mounted.push({ script, context });
        const text = document.createElement('p');
        text.textContent = `Page ${script.split('/').pop()} for ${context.user.email}`;
        element.append(text);
        return () => cleaned.push(script);
      },
    };
  };
  return { loadModule, mounted, cleaned, loaded };
}

export const LICENSE_TEXT = 'MIT License\n\nCopyright (c) 2026 Theriark\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\nof this software.\n';
export const NOTICE_TEXT = `${PRODUCT_NAME}\nCopyright 2026 Theriark\n`;
export const THIRD_PARTY_TEXT = Array.from({ length: 120 }, (_, index) => `package-${index} 1.0.${index} MIT\n  Permission is hereby granted, free of charge.`).join('\n');

export const ALL_NOTICES: readonly LicenceNotice[] = [
  { name: 'LICENSE', text: LICENSE_TEXT },
  { name: 'NOTICE', text: NOTICE_TEXT },
  { name: 'THIRD_PARTY_NOTICES', text: THIRD_PARTY_TEXT },
];
