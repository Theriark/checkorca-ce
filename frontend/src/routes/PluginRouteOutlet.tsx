import { useRouterState } from '@tanstack/react-router';

import { usePluginSlot } from '../plugins/slots';
import { InShellNotFound } from './NotFoundPage';

/** Resolves the exact path against the plugin route slot; the in-shell 404
 *  otherwise (the shell is already on screen). */
export function PluginRouteOutlet() {
  const routes = usePluginSlot('routes');
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const match = routes.find((route) => route.path === pathname);
  if (!match) {
    return <InShellNotFound />;
  }
  const Component = match.component;
  return <Component />;
}
