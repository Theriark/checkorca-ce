/** Users and API tokens on TanStack Query. Secrets never enter a cache:
 *  creating a token (its value is in the answer), creating a user and setting
 *  a password (the password is in the request) are plain calls, not
 *  mutations, so neither the query cache nor the mutation cache ever holds
 *  them; the list is refetched, and a token's value lives only in the reveal
 *  panel. */
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { tokensApi, usersApi, type CreatedToken, type NewToken, type NewUser, type TokenOut, type UserOut, type UserPatch } from '../../api/users';

export const USERS_KEY = ['users'] as const;
export const TOKENS_KEY = ['tokens'] as const;
export const PAGE_SIZE = 100;

export function useUserList(enabled = true) {
  return useInfiniteQuery({
    queryKey: [...USERS_KEY, 'list'],
    enabled,
    queryFn: ({ pageParam, signal }) => usersApi.list({ cursor: pageParam, limit: PAGE_SIZE }, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
  });
}

/** Every user, to name the creator of a token. */
export function useUserOptions(enabled = true) {
  return useQuery({
    queryKey: [...USERS_KEY, 'options'],
    enabled,
    queryFn: async ({ signal }) => {
      const items: UserOut[] = [];
      let cursor: string | null = null;
      do {
        const page = await usersApi.list({ cursor, limit: 200 }, signal);
        items.push(...page.items);
        cursor = page.next_cursor;
      } while (cursor);
      return items;
    },
  });
}

export function useTokenList(enabled = true) {
  return useInfiniteQuery({
    queryKey: [...TOKENS_KEY, 'list'],
    enabled,
    queryFn: ({ pageParam, signal }) => tokensApi.list({ cursor: pageParam, limit: PAGE_SIZE }, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
  });
}

function useAfter(key: readonly string[]) {
  const queryClient = useQueryClient();
  return () => void queryClient.invalidateQueries({ queryKey: key });
}

/** Create a user. A plain call, not a mutation: the initial password is in
 *  the request only and never in the mutation cache. */
export function useCreateUser() {
  const after = useAfter(USERS_KEY);
  return async (body: NewUser) => {
    const created = await usersApi.create(body);
    after();
    return created;
  };
}

/** Set a new password. A plain call for the same reason as useCreateUser. */
export function useSetPassword() {
  const after = useAfter(USERS_KEY);
  return async (userId: string, password: string) => {
    const saved = await usersApi.update(userId, { password });
    after();
    return saved;
  };
}

/** Role and disabled changes; these variables carry no secret. */
export function useUpdateUser() {
  const after = useAfter(USERS_KEY);
  return useMutation({
    mutationFn: ({ userId, body }: { readonly userId: string; readonly body: UserPatch }) => usersApi.update(userId, body),
    onSuccess: after,
  });
}

/** Delete an account. Its tokens lose their creator, so both lists refresh;
 *  the answer says which of them still work. */
export function useDeleteUser() {
  const afterUsers = useAfter(USERS_KEY);
  const afterTokens = useAfter(TOKENS_KEY);
  return useMutation({
    mutationFn: (userId: string) => usersApi.remove(userId),
    onSuccess: () => {
      afterUsers();
      afterTokens();
    },
  });
}

export function useRevokeToken() {
  const after = useAfter(TOKENS_KEY);
  return useMutation({ mutationFn: (tokenId: string) => tokensApi.revoke(tokenId), onSuccess: after });
}

/** Split a created token into the listed row and the value shown once. */
export function splitCreatedToken(created: CreatedToken): { readonly row: TokenOut; readonly value: string } {
  const { token, ...row } = created;
  return { row, value: token };
}

/** Create a token and refresh the list. Returns the answer to the caller
 *  only; nothing of it is written to the cache. */
export function useCreateToken() {
  const queryClient = useQueryClient();
  return async (body: NewToken) => {
    const created = await tokensApi.create(body);
    void queryClient.invalidateQueries({ queryKey: TOKENS_KEY });
    return splitCreatedToken(created);
  };
}
