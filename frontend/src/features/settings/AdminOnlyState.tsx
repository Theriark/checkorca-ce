/** The designed "Admins only" state of the Users and API tokens pages: for a
 *  technician who opens the address, and for any 403 the API answers there
 *  (a role changed in another session). Never blank, never the crash page. */
import { Link } from '@tanstack/react-router';
import { ShieldAlert } from 'lucide-react';

import { EmptyState } from '../../components/ui/EmptyState';
import { strings } from '../../strings';
import '../features.css';

export function AdminOnlyState({ lead }: { readonly lead: string }) {
  return (
    <div className="co-card co-adminonly" data-testid="admin-only">
      <span className="co-adminonly__icon" aria-hidden="true">
        <ShieldAlert size={28} strokeWidth={1.75} />
      </span>
      <EmptyState
        visual="none"
        // Straight under the page h1: an h2, so no level is skipped.
        headingLevel={2}
        title={strings.adminOnly.title}
        description={lead}
        action={
          <Link to="/" className="co-button co-button--secondary co-button--md">
            <span className="co-button__label">{strings.adminOnly.back}</span>
          </Link>
        }
      />
    </div>
  );
}
