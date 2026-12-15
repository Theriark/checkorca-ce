/** Typed calls of the user and API token routes (docs/openapi.json), admin
 *  only: a technician gets 403 problem details. */
import { api } from './client';
import type { components, paths } from './schema';

export type UserOut = components['schemas']['UserOut'];
export type UserPage = components['schemas']['UserPage'];
export type NewUser = components['schemas']['NewUser'];
export type UserPatch = components['schemas']['UserPatch'];
export type UserRole = UserOut['role'];

export type TokenOut = components['schemas']['TokenOut'];
export type TokenPage = components['schemas']['TokenPage'];
export type NewToken = components['schemas']['NewToken'];
export type CreatedToken = components['schemas']['CreatedToken'];
export type TokenScope = TokenOut['scope'];

type PageQuery = NonNullable<paths['/api/v1/users']['get']['parameters']['query']>;

export const USER_ROLES: readonly UserRole[] = ['technician', 'admin'];
export const TOKEN_SCOPES: readonly TokenScope[] = ['ingest', 'read'];

export const usersApi = {
  list: (query: PageQuery = {}, signal?: AbortSignal) =>
    api.get<UserPage>('/users', { query: { cursor: query.cursor ?? undefined, limit: query.limit }, signal }),
  /** 409 when the address is taken, 422 for a password under 12 characters. */
  create: (body: NewUser) => api.post<UserOut>('/users', { body }),
  /** 409 when the change would leave no enabled admin. */
  update: (userId: string, body: UserPatch) => api.patch<UserOut>(`/users/${encodeURIComponent(userId)}`, { body }),
  remove: (userId: string) => api.delete<undefined>(`/users/${encodeURIComponent(userId)}`),
};

export const tokensApi = {
  list: (query: PageQuery = {}, signal?: AbortSignal) =>
    api.get<TokenPage>('/tokens', { query: { cursor: query.cursor ?? undefined, limit: query.limit }, signal }),
  /** The token value is in this answer only: the caller keeps it in the
   *  reveal panel's state and never in the query cache. */
  create: (body: NewToken) => api.post<CreatedToken>('/tokens', { body }),
  /** Revokes; the row stays listed with revoked_at. */
  revoke: (tokenId: string) => api.delete<undefined>(`/tokens/${encodeURIComponent(tokenId)}`),
};
