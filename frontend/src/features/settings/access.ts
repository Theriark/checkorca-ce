/** Shared pieces of the Settings sub-pages: the sub-navigation entries (General,
 *  Users and API tokens for admins; Edition and Licences for every reader), the
 *  role and scope icons, and a user's state. */
import { Award, Download, Eye, KeyRound, ScrollText, ShieldCheck, SlidersHorizontal, Users, Wrench, type LucideIcon } from 'lucide-react';

import type { Role } from '../../api/auth';
import type { TokenScope, UserOut, UserRole } from '../../api/users';
import { SETTINGS_EDITION_PATH, SETTINGS_LICENCES_PATH, SETTINGS_TOKENS_PATH, SETTINGS_USERS_PATH } from '../../routes/sections';
import { strings } from '../../strings';

export interface SettingsNavItem {
  readonly to: '/settings' | typeof SETTINGS_USERS_PATH | typeof SETTINGS_TOKENS_PATH | typeof SETTINGS_EDITION_PATH | typeof SETTINGS_LICENCES_PATH;
  readonly label: string;
  readonly icon: LucideIcon;
  readonly roles: readonly Role[];
}

export const SETTINGS_NAV: readonly SettingsNavItem[] = [
  { to: '/settings', label: strings.settingsNav.general, icon: SlidersHorizontal, roles: ['admin'] },
  { to: SETTINGS_USERS_PATH, label: strings.settingsNav.users, icon: Users, roles: ['admin'] },
  { to: SETTINGS_TOKENS_PATH, label: strings.settingsNav.tokens, icon: KeyRound, roles: ['admin'] },
  { to: SETTINGS_EDITION_PATH, label: strings.settingsNav.edition, icon: Award, roles: ['admin', 'technician'] },
  { to: SETTINGS_LICENCES_PATH, label: strings.settingsNav.licences, icon: ScrollText, roles: ['admin', 'technician'] },
];

export function settingsNavFor(role: Role | null | undefined): readonly SettingsNavItem[] {
  return SETTINGS_NAV.filter((item) => role !== null && role !== undefined && item.roles.includes(role));
}

export const ROLE_ICONS: Record<UserRole, LucideIcon> = { admin: ShieldCheck, technician: Wrench };
export const SCOPE_ICONS: Record<TokenScope, LucideIcon> = { ingest: Download, read: Eye };

export type UserState = 'active' | 'disabled' | 'locked';

/** Disabled wins over a lock; a lock that has run out is active again. */
export function userState(user: UserOut, now: Date = new Date()): UserState {
  if (user.disabled) {
    return 'disabled';
  }
  if (user.locked_until && new Date(user.locked_until).getTime() > now.getTime()) {
    return 'locked';
  }
  return 'active';
}
