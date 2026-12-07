/** The chips and badges of the Users and API tokens pages: the role and the
 *  scope as icon plus word, a user's and a token's state as a status badge
 *  with icon, word and colour (never colour alone). */
import { Ban, CircleCheck, Lock, type LucideIcon } from 'lucide-react';

import type { TokenOut, TokenScope, UserOut, UserRole } from '../../api/users';
import { fill, formatShortDateTime } from '../../lib/format';
import { strings } from '../../strings';
import { ROLE_ICONS, SCOPE_ICONS, userState } from './access';
import '../features.css';

function Chip({ icon: Icon, label, kind }: { readonly icon: LucideIcon; readonly label: string; readonly kind: string }) {
  return (
    <span className={`co-kind co-kind--sm co-kind--${kind}`} data-kind={kind}>
      <Icon className="co-kind__icon" size={12} aria-hidden="true" strokeWidth={2.25} />
      <span className="co-kind__label">{label}</span>
    </span>
  );
}

export function RoleBadge({ role }: { readonly role: UserRole }) {
  return <Chip icon={ROLE_ICONS[role]} label={strings.users.roles[role]} kind={role} />;
}

export function ScopeBadge({ scope }: { readonly scope: TokenScope }) {
  return <Chip icon={SCOPE_ICONS[scope]} label={strings.tokens.scopes[scope]} kind={scope} />;
}

function StatusBadge({ tone, icon: Icon, label, title }: { readonly tone: 'success' | 'warning' | 'muted'; readonly icon: LucideIcon; readonly label: string; readonly title?: string }) {
  return (
    <span className={`co-badge co-badge--${tone} co-badge--sm`} title={title}>
      <Icon className="co-badge__icon" aria-hidden="true" size={12} strokeWidth={2.25} />
      <span className="co-badge__label">{label}</span>
    </span>
  );
}

export function UserStateBadge({ user }: { readonly user: UserOut }) {
  const state = userState(user);
  if (state === 'disabled') {
    return <StatusBadge tone="muted" icon={Ban} label={strings.users.states.disabled} />;
  }
  if (state === 'locked' && user.locked_until) {
    return <StatusBadge tone="warning" icon={Lock} label={fill(strings.users.states.locked, { time: formatShortDateTime(user.locked_until) })} title={strings.users.lockedHint} />;
  }
  return <StatusBadge tone="success" icon={CircleCheck} label={strings.users.states.active} />;
}

export function TokenStateBadge({ token }: { readonly token: TokenOut }) {
  if (token.revoked_at) {
    return <StatusBadge tone="muted" icon={Ban} label={strings.tokens.states.revoked} />;
  }
  return <StatusBadge tone="success" icon={CircleCheck} label={strings.tokens.states.active} />;
}
