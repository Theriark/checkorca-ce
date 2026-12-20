/**
 * /ext/<id>: the page of a server UI extension (plugins/extensions.ts). It
 * waits for the edition, finds the page among those of the loaded plugins,
 * loads its ES module and calls mount with the element and the context; the
 * function mount returns runs when the page is left. An unknown id, a page
 * of a refused plugin, or an admin page for a technician is the 404 page.
 * They render the in-shell 404 (no second toolbar or <main>).
 * A settings page keeps the Settings sub-navigation above it.
 */
import { useParams } from '@tanstack/react-router';
import { Blocks, Settings } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';

import { useAuth } from '../auth/useAuth';
import { ErrorState } from '../components/ui/ErrorState';
import { Skeleton, SkeletonGroup } from '../components/ui/Skeleton';
import { PageHeader } from '../features/shared/PageHeader';
import { SettingsNav } from '../features/settings/SettingsNav';
import { fill } from '../lib/format';
import { isExtensionModule, useExtensions, type ExtensionEntry, type UiExtensionCleanup } from '../plugins/extensions';
import { strings } from '../strings';
import { useTheme } from '../theme/useTheme';
import { InShellNotFound } from './NotFoundPage';

type Mounting = { readonly state: 'loading' } | { readonly state: 'ready' } | { readonly state: 'failed' } | { readonly state: 'no-mount' };

function ExtensionView({ extension }: { readonly extension: ExtensionEntry }) {
  const { loadModule } = useExtensions();
  const { user } = useAuth();
  const { theme } = useTheme();
  const host = useRef<HTMLDivElement>(null);
  const [mounting, setMounting] = useState<Mounting>({ state: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const email = user?.email ?? '';
  const role = user?.role ?? 'technician';

  useEffect(() => {
    const element = host.current;
    let cancelled = false;
    let cleanup: UiExtensionCleanup | undefined;
    setMounting({ state: 'loading' });
    // A new address on a retry: the browser keeps a failed module import.
    const script = attempt === 0 ? extension.script : `${extension.script}${extension.script.includes('?') ? '&' : '?'}attempt=${attempt}`;
    loadModule(script).then(
      (module) => {
        if (cancelled) {
          return;
        }
        if (!isExtensionModule(module) || !element) {
          setMounting({ state: 'no-mount' });
          return;
        }
        try {
          const result = module.mount(element, { user: { email, role }, theme, apiBase: `/api/v1/ext/${extension.plugin}/` });
          cleanup = typeof result === 'function' ? result : undefined;
          setMounting({ state: 'ready' });
        } catch {
          setMounting({ state: 'failed' });
        }
      },
      () => {
        if (!cancelled) {
          setMounting({ state: 'failed' });
        }
      },
    );
    return () => {
      cancelled = true;
      cleanup?.();
      element?.replaceChildren();
    };
    // theme is read once per mount; the page follows the theme through CSS.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [extension.script, extension.plugin, loadModule, attempt, email, role]);

  const copy = strings.extensions;
  return (
    <>
      {mounting.state === 'loading' && (
        <SkeletonGroup className="co-stack" label={copy.loadingLabel}>
          <Skeleton height={240} radius="md" />
        </SkeletonGroup>
      )}
      {mounting.state === 'failed' && (
        <ErrorState title={copy.failedTitle} description={fill(copy.failedLead, { title: extension.title })} onRetry={() => setAttempt((value) => value + 1)} />
      )}
      {mounting.state === 'no-mount' && <ErrorState title={copy.noMountTitle} description={fill(copy.noMountLead, { title: extension.title })} />}
      <div ref={host} className="co-extension" data-testid="extension-host" hidden={mounting.state !== 'ready'} />
    </>
  );
}

export function ExtensionPage() {
  const { extensionId } = useParams({ strict: false }) as { readonly extensionId?: string };
  const { status, all, visible, error, retry, retrying } = useExtensions();
  const extension = visible.find((entry) => entry.id === extensionId);
  const settings = extension?.placement === 'settings';

  if (!extension) {
    if (status === 'error') {
      return (
        <div className="co-page">
          <PageHeader icon={Blocks} title={strings.extensions.pageTitle} />
          <ErrorState error={error} onRetry={retry} retrying={retrying} />
        </div>
      );
    }
    if (status === 'loading') {
      return (
        <div className="co-page">
          <SkeletonGroup className="co-stack" label={strings.extensions.loadingLabel}>
            <Skeleton height={56} width="40%" radius="md" />
            <Skeleton height={240} radius="md" />
          </SkeletonGroup>
        </div>
      );
    }
    // Ready (or no session): an unknown page, a refused plugin's page, or an
    // admin page for a technician.
    const hidden = all.some((entry) => entry.id === extensionId);
    return <InShellNotFound reason={hidden ? strings.notFound.adminOnly : strings.notFound.unknownExtension} />;
  }
  return (
    <div className="co-page">
      <PageHeader icon={settings ? Settings : Blocks} title={extension.title} lead={fill(strings.extensions.from, { plugin: extension.plugin })} />
      {settings && <SettingsNav />}
      <ExtensionView key={extension.id} extension={extension} />
    </div>
  );
}
