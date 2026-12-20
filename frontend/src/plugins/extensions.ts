/**
 * Server UI extensions (extension API level 1, app/ext/ui.py): the pages a
 * plugin on the server adds to the web app. GET /api/v1/edition lists each
 * plugin with its ui_extensions; the PluginHost keeps those of the loaded
 * plugins (a refused plugin adds nothing) and the shell shows an entry for
 * each one the user's role may see: in the sidebar for placement main, in
 * the Settings sub-navigation for placement settings. The page lives at
 * /ext/<id> and loads the extension's script, an ES module the plugin serves
 * under /api/v1/ext/<plugin>/, which must export
 *
 *   mount(element: HTMLElement, context: UiExtensionContext): void | (() => void)
 *
 * mount draws the page into element; the function it returns, if any, runs
 * when the page is left. The Community Edition ships no extension.
 */
import { createContext, useContext } from 'react';

import type { Role } from '../api/auth';
import type { PluginOut, UiExtensionOut, UiPlacement } from '../api/edition';

export const EXTENSION_PATH = '/ext/$extensionId';

/** /ext/<id>: one path segment after /ext, nothing else. */
export function isExtensionPath(pathname: string): boolean {
  return /^\/ext\/[^/]+$/.test(pathname);
}

export function extensionPath(id: string): string {
  return `/ext/${id}`;
}

/** One page of a loaded plugin, with the plugin it came from. */
export interface ExtensionEntry extends UiExtensionOut {
  readonly plugin: string;
}

/** What mount receives: who is signed in, the theme in effect and where the
 *  plugin's own API lives. */
export interface UiExtensionContext {
  readonly user: { readonly email: string; readonly role: Role };
  readonly theme: 'light' | 'dark';
  readonly apiBase: string;
}

export type UiExtensionCleanup = () => void;

export interface UiExtensionModule {
  readonly mount: (element: HTMLElement, context: UiExtensionContext) => void | UiExtensionCleanup;
}

export type ModuleLoader = (script: string) => Promise<unknown>;

/** The browser's own module loader. The script lies under /api/v1/ext/, so
 *  the Content-Security-Policy's script-src 'self' allows it. */
export const importModule: ModuleLoader = (script) => import(/* @vite-ignore */ script);

export function isExtensionModule(value: unknown): value is UiExtensionModule {
  return typeof value === 'object' && value !== null && typeof (value as { mount?: unknown }).mount === 'function';
}

/** The pages of the loaded plugins, in plugin order; refused plugins add none. */
export function loadedExtensions(plugins: readonly PluginOut[]): readonly ExtensionEntry[] {
  return plugins
    .filter((plugin) => plugin.status === 'loaded')
    .flatMap((plugin) => plugin.ui_extensions.map((page) => ({ ...page, plugin: plugin.name })));
}

/** min_role admin hides a page from technicians; technician shows it to both. */
export function canSee(extension: UiExtensionOut, role: Role | null | undefined): boolean {
  if (!role) {
    return false;
  }
  return extension.min_role === 'technician' || role === 'admin';
}

export type ExtensionsStatus = 'idle' | 'loading' | 'ready' | 'error';

export interface ExtensionsValue {
  /** idle: nobody signed in; loading and error: the edition request. */
  readonly status: ExtensionsStatus;
  /** Every page of the loaded plugins, before the role filter. */
  readonly all: readonly ExtensionEntry[];
  /** The pages the signed-in user may open. */
  readonly visible: readonly ExtensionEntry[];
  readonly error: unknown;
  readonly retry: () => void;
  readonly retrying: boolean;
  readonly loadModule: ModuleLoader;
}

export const EMPTY_EXTENSIONS: ExtensionsValue = {
  status: 'idle',
  all: [],
  visible: [],
  error: null,
  retry: () => undefined,
  retrying: false,
  loadModule: importModule,
};

export const ExtensionsContext = createContext<ExtensionsValue>(EMPTY_EXTENSIONS);

export function useExtensions(): ExtensionsValue {
  return useContext(ExtensionsContext);
}

/** The pages the signed-in user may open at one placement. */
export function useUiExtensions(placement: UiPlacement): readonly ExtensionEntry[] {
  return useExtensions().visible.filter((extension) => extension.placement === placement);
}
