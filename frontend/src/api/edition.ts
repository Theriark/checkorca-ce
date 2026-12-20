/** Typed calls of the edition routes (docs/extension-api.md, Edition and
 *  licences): the running edition with its plugins, and the licence notices. */
import { api } from './client';
import type { components } from './schema';

export type EditionOut = components['schemas']['EditionOut'];
export type PluginOut = components['schemas']['PluginOut'];
export type UiExtensionOut = components['schemas']['UiExtensionOut'];
export type UiPlacement = components['schemas']['UiPlacement'];
export type LicenceNotice = components['schemas']['LicenceNotice'];
export type NoticeName = components['schemas']['NoticeName'];

export const editionApi = {
  get: (signal?: AbortSignal) => api.get<EditionOut>('/edition', { signal }),
  licences: (signal?: AbortSignal) => api.get<LicenceNotice[]>('/edition/licences', { signal }),
};
