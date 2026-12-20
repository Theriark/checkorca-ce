/**
 * The 404 state in two frames that share one content block, so the wording
 * never drifts:
 *
 * - NotFoundPage, stand-alone, for addresses outside the shell (the root
 *   catch-all, a section the role may not open, the closed first-run page):
 *   its own toolbar (logo, theme toggle) and its own <main>.
 * - InShellNotFound, for routes rendered inside the signed-in shell (a
 *   plugin page that is unknown, refused or for admins only): no toolbar and
 *   no <main>, since the shell already has both; the h1 is the page title,
 *   like every other in-shell page.
 */
import { Link, useRouterState } from '@tanstack/react-router';
import { ArrowLeft } from 'lucide-react';

import { useAuth } from '../auth/useAuth';
import { NightRibbonMark } from '../ribbon/NightRibbonMark';
import { Logo } from '../shell/Logo';
import { ThemeToggle } from '../shell/ThemeToggle';
import { strings } from '../strings';
import './routes.css';

export interface NotFoundProps {
  /** One sentence on why; "There is nothing at this address." by default. */
  readonly reason?: string;
}

function NotFoundContent({ reason }: NotFoundProps) {
  const { status } = useAuth();
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const signedIn = status === 'signed-in';
  return (
    <div className="co-notfound__body">
      <NightRibbonMark variant="empty" width={280} />
      <p className="co-notfound__code tabular" aria-hidden="true">
        404
      </p>
      <h1 className="co-notfound__title">{strings.notFound.title}</h1>
      <p className="co-notfound__lead">{reason ?? strings.notFound.lead}</p>
      <p className="co-notfound__path">
        <span className="caps">{strings.notFound.pathLabel}</span>
        <code>{pathname}</code>
      </p>
      <Link to={signedIn ? '/' : '/login'} className="co-notfound__link">
        <ArrowLeft size={16} aria-hidden="true" />
        {signedIn ? strings.notFound.toHome : strings.notFound.toLogin}
      </Link>
    </div>
  );
}

export function NotFoundPage({ reason }: NotFoundProps) {
  return (
    <main className="co-notfound">
      <div className="co-notfound__toolbar">
        <Logo variant="horizontal" width={168} />
        <ThemeToggle />
      </div>
      <NotFoundContent reason={reason} />
    </main>
  );
}

export function InShellNotFound({ reason }: NotFoundProps) {
  return (
    <section className="co-page co-notfound--inshell" data-testid="not-found">
      <NotFoundContent reason={reason} />
    </section>
  );
}
