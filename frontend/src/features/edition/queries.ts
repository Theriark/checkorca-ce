/** The edition and the licence notices. Both change only with a restart of
 *  the server (a plugin installed, a new image), so they stay fresh for the
 *  session; the Edition page and the PluginHost share the edition query. */
import { useQuery } from '@tanstack/react-query';

import { editionApi } from '../../api/edition';

export const EDITION_KEY = ['edition'] as const;
export const LICENCES_KEY = [...EDITION_KEY, 'licences'] as const;

export function useEdition(enabled = true) {
  return useQuery({
    queryKey: EDITION_KEY,
    queryFn: ({ signal }) => editionApi.get(signal),
    enabled,
    staleTime: Infinity,
  });
}

export function useLicences() {
  return useQuery({
    queryKey: LICENCES_KEY,
    queryFn: ({ signal }) => editionApi.licences(signal),
    staleTime: Infinity,
  });
}
