/**
 * The sub-navigation of Settings: General (the digest and what follows),
 * Users and API tokens. Every entry is for admins; a technician sees none of
 * them (the whole Settings section is admin only), so the bar renders
 * nothing for that role.
 */
import { Link, useRouterState } from '@tanstack/react-router';

import { useAuth } from '../../auth/useAuth';
import { strings } from '../../strings';
import { settingsNavFor } from './access';
import '../features.css';

export function SettingsNav() {
  const { user } = useAuth();
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const items = settingsNavFor(user?.role);
  if (items.length === 0) {
    return null;
  }
  return (
    <nav className="co-subnav" aria-label={strings.settingsNav.label}>
      <ul className="co-subnav__list">
        {items.map((item) => {
          const active = pathname === item.to;
          const Icon = item.icon;
          return (
            <li key={item.to}>
              <Link to={item.to} className={active ? 'co-subnav__link co-subnav__link--active' : 'co-subnav__link'} aria-current={active ? 'page' : undefined}>
                <Icon size={16} aria-hidden="true" />
                {item.label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
