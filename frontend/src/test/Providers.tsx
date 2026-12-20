import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';

import { AuthProvider } from '../auth/AuthProvider';
import { ToastProvider } from '../components/ui/Toast';
import { PluginHost } from '../plugins/PluginHost';
import type { ModuleLoader } from '../plugins/extensions';
import type { FrontendPlugin } from '../plugins/index';
import { ThemeProvider } from '../theme/ThemeProvider';

function testQueryClient(): QueryClient {
  return new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } });
}

export function Providers({
  children,
  plugins,
  queryClient,
  loadModule,
}: {
  readonly children: ReactNode;
  readonly plugins?: readonly FrontendPlugin[];
  readonly queryClient?: QueryClient;
  readonly loadModule?: ModuleLoader;
}) {
  return (
    <ThemeProvider>
      <QueryClientProvider client={queryClient ?? testQueryClient()}>
        <ToastProvider>
          <AuthProvider>
            <PluginHost plugins={plugins ?? []} loadModule={loadModule}>{children}</PluginHost>
          </AuthProvider>
        </ToastProvider>
      </QueryClientProvider>
    </ThemeProvider>
  );
}
