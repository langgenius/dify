import type { ConversationLogExportStatusResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { RouterUtils } from '@orpc/tanstack-query'
import type { MutationFunctionContext, QueryClient, QueryKey } from '@tanstack/react-query'
import type { ConsoleClient } from '../index'
import { invalidateQueryKeys } from '@/service/query-invalidation'

export function logExportMutationPolicies<Scope>(
  latestKey: (params: Scope) => QueryKey,
  statusKey: (params: Scope & { task_id: string }) => QueryKey,
) {
  type ExportInput = { params: Scope }
  type TaskInput = { params: Scope & { task_id: string } }
  // Each write owns a small set of export keys; other queries in the domain stay fresh.
  const meta = { invalidate: false } as const

  return {
    post: {
      mutationOptions: {
        meta,
        onSuccess: async (
          _created: unknown,
          { params }: ExportInput,
          _result: unknown,
          { client }: MutationFunctionContext,
        ) => {
          const key = latestKey(params)
          // Progress opens from the response, and the next open of Filters reads latest.
          // Stop any earlier request so it cannot clear the stale flag.
          await client.cancelQueries({ queryKey: key, exact: true })
          return invalidateQueryKeys(client, [key], { exact: true, refetchType: 'none' })
        },
        onError: (
          _error: unknown,
          { params }: ExportInput,
          _result: unknown,
          { client }: MutationFunctionContext,
        ) => {
          // The task may have been saved even if its create response was lost.
          return invalidateQueryKeys(client, [latestKey(params)])
        },
      },
    },
    byTaskId: {
      cancel: {
        post: {
          mutationOptions: {
            meta,
            onSettled: async (
              canceled: ConversationLogExportStatusResponse | undefined,
              _error: unknown,
              { params }: TaskInput,
              _result: unknown,
              { client }: MutationFunctionContext,
            ) => {
              const taskKey = statusKey(params)
              const latest = latestKey(params)
              if (!canceled) return invalidateQueryKeys(client, [taskKey, latest])

              await client.cancelQueries({ queryKey: taskKey, exact: true })
              client.setQueryData(taskKey, canceled)
              return invalidateQueryKeys(client, [latest])
            },
          },
        },
      },
      put: {
        mutationOptions: {
          meta,
          // A lost response can also leave the desired preference in place.
          onSettled: (
            _data: unknown,
            _error: unknown,
            { params }: TaskInput,
            _result: unknown,
            { client }: MutationFunctionContext,
          ) => invalidateQueryKeys(client, [statusKey(params)]),
        },
      },
    },
  }
}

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
