/**
 * PluginHost: hands the app what the plugins add, from two sources.
 *
 * - Build-time plugins (src/plugins/<name>/index.ts): routes, menu,
 *   dashboardWidgets, clientTabs, settingsPages. The Community Edition
 *   builds none, so every slot is empty.
 * - Server plugins (extension API level 1): the UI extensions of the loaded
 *   plugins in GET /api/v1/edition, asked once a user is signed in. A
 *   refused plugin adds nothing; min_role hides admin pages from
 *   technicians (extensions.ts). The Community Edition answers no plugin.
 *
 * The tests mount the host with a plugin of their own (src/test, e2e), never
 * one in the product bundle.
 */
import { useContext, useMemo, type ReactNode } from 'react';

import { AuthContext } from '../auth/context';
import { useEdition } from '../features/edition/queries';
import { ExtensionsContext, importModule, loadedExtensions, canSee, type ExtensionsValue, type ModuleLoader } from './extensions';
import { plugins as discoveredPlugins, type FrontendPlugin } from './index';
import { PluginSlotsContext, collectSlots } from './slots';

export interface PluginHostProps {
  /** Defaults to the plugins discovered at build time. */
  readonly plugins?: readonly FrontendPlugin[];
  /** Loads an extension's ES module; the browser's import() by default. */
  readonly loadModule?: ModuleLoader;
  readonly children: ReactNode;
}

export function PluginHost({ plugins = discoveredPlugins, loadModule = importModule, children }: PluginHostProps) {
  const slots = useMemo(() => collectSlots(plugins), [plugins]);
  const user = useContext(AuthContext)?.user ?? null;
  const edition = useEdition(user !== null);
  const { data, error, isPending, isError, isFetching, refetch } = edition;

  const extensions = useMemo<ExtensionsValue>(() => {
    const all = user ? loadedExtensions(data?.plugins ?? []) : [];
    return {
      status: !user ? 'idle' : data ? 'ready' : isError ? 'error' : isPending ? 'loading' : 'ready',
      all,
      visible: all.filter((extension) => canSee(extension, user?.role)),
      error,
      retry: () => void refetch(),
      retrying: isFetching,
      loadModule,
    };
  }, [data, error, isError, isFetching, isPending, loadModule, refetch, user]);

  return (
    <PluginSlotsContext.Provider value={slots}>
      <ExtensionsContext.Provider value={extensions}>{children}</ExtensionsContext.Provider>
    </PluginSlotsContext.Provider>
  );
}
