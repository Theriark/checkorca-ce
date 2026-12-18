/** The result of disabling or deleting a user who made API tokens that still
 *  work (C11-S finding 4): how many, each label with its scope, and the way to API tokens
 *  to revoke them. Tokens belong to the installation and outlive their
 *  creator by design; the admin decides which ones stop. Shown only when the
 *  answer names at least one active token. */
import { Link } from '@tanstack/react-router';
import { KeyRound } from 'lucide-react';

import type { TokenRef } from '../../api/users';
import { Alert } from '../../components/ui/Alert';
import { Button } from '../../components/ui/Button';
import { Dialog } from '../../components/ui/Dialog';
import { fill } from '../../lib/format';
import { strings } from '../../strings';
import { ScopeBadge } from './AccessBadges';
import '../features.css';

export interface TokensLeftResult {
  readonly kind: 'disable' | 'delete';
  readonly email: string;
  readonly tokens: readonly TokenRef[];
}

export function TokensLeftDialog({ result, onClose }: { readonly result: TokensLeftResult | null; readonly onClose: () => void }) {
  const copy = strings.users;
  const tokens = result?.tokens ?? [];
  const name = result?.email ?? '';
  return (
    <Dialog
      open={result !== null}
      onOpenChange={(next) => {
        if (!next) {
          onClose();
        }
      }}
      title={result?.kind === 'delete' ? copy.deleted : copy.disabled}
      description={fill(result?.kind === 'delete' ? copy.deletedLead : copy.disabledLead, { name })}
      size="sm"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {strings.common.close}
          </Button>
          <Link to="/settings/tokens" className="co-button co-button--primary co-button--md" onClick={onClose}>
            <KeyRound size={16} aria-hidden="true" />
            {copy.tokensLeftLink}
          </Link>
        </>
      }
    >
      {tokens.length > 0 && (
        <Alert tone="warning" title={tokens.length === 1 ? copy.tokensLeftOne : fill(copy.tokensLeft, { count: tokens.length })}>
          <p className="co-tokensleft__lead">{copy.tokensLeftLead}</p>
          <ul className="co-tokensleft__list" aria-label={copy.tokensLeftList}>
            {tokens.map((token) => (
              <li key={token.id} className="co-tokensleft__item">
                <KeyRound size={14} aria-hidden="true" />
                <span className="co-tokensleft__label">{token.label}</span>
                <ScopeBadge scope={token.scope} />
              </li>
            ))}
          </ul>
        </Alert>
      )}
    </Dialog>
  );
}
