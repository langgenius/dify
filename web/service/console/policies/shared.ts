import type { RouterUtils } from '@orpc/tanstack-query'
import type { QueryClient, QueryKey } from '@tanstack/react-query'
import type { ConsoleClient } from '../index'
import { invalidateQueryKeys } from '@/service/query-invalidation'

export async function refreshAgentTagCatalogs(
  query: RouterUtils<ConsoleClient>,
  client: QueryClient,
) {
  return invalidateQueryKeys(client, [
    query.tags.get.queryKey({ input: { query: { type: 'agent' } } }),
  ])
}

export function invalidateHumanInputContactQueries(
  query: RouterUtils<ConsoleClient>,
  client: QueryClient,
) {
  return invalidateQueryKeys(client, [
    query.workspaces.current.humanInput.v2.contacts.key(),
    query.workspaces.current.humanInput.v2.contactOptions.key(),
    query.workspaces.current.humanInput.v2.imIdentities.key(),
    query.workspaces.current.humanInput.v2.organizationCandidates.key(),
  ])
}

/**
 * Adds a created key to its cached key lists, then refreshes them in the background.
 * Create dialogs show the key's one-time secret as soon as the create resolves, so
 * they must not wait for the list refetch; writing the key keeps the list current.
 */
export async function addCreatedKeyToLists<TKey extends { id: string }>(
  client: QueryClient,
  listKey: QueryKey,
  created: TKey,
) {
  // A list read that started before the create must not land over the new key.
  if (client.isFetching({ queryKey: listKey })) await client.cancelQueries({ queryKey: listKey })
  client.setQueriesData<{ data: TKey[] }>({ queryKey: listKey }, (list) =>
    list && !list.data.some((key) => key.id === created.id)
      ? { ...list, data: [...list.data, created] }
      : list,
  )
  void invalidateQueryKeys(client, [listKey])
}
