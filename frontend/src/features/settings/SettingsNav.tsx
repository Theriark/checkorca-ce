/**
 * The sub-navigation of Settings: General, Users and API tokens for admins;
 * Edition and Licences for every reader, so a technician sees those two
 * only; then the Settings pages of loaded server plugins the role may open
 * (placement settings, PluginHost).
 */
import { Link, useRouterState } from '@tanstack/react-router';
import { Blocks } from 'lucide-react';

import { useAuth } from '../../auth/useAuth';
import { extensionPath, useUiExtensions } from '../../plugins/extensions';
import { strings } from '../../strings';
import { settingsNavFor } from './access';
import '../features.css';

export function SettingsNav() {
  const { user } = useAuth();
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const extensions = useUiExtensions('settings');
  const items = [
    ...settingsNavFor(user?.role),
    ...extensions.map((extension) => ({ to: extensionPath(extension.id), label: extension.title, icon: Blocks })),
  ];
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
