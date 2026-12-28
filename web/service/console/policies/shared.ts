import type { LogDeletionTaskResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { LogExportResultsResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { RouterUtils } from '@orpc/tanstack-query'
import type {
  DataTag,
  InfiniteData,
  MutationFunctionContext,
  QueryClient,
  QueryKey,
} from '@tanstack/react-query'
import type { ConsoleClient } from '../index'
import { invalidateQueryKeys } from '@/service/query-invalidation'

function refreshLogExportResults(query: RouterUtils<ConsoleClient>, client: QueryClient) {
  void invalidateQueryKeys(client, [query.workspaces.current.logExports.results.get.key()])
}

export async function removeLogExportResult(
  query: RouterUtils<ConsoleClient>,
  client: QueryClient,
  taskId: string,
) {
  const queryKey = query.workspaces.current.logExports.results.get.key({ type: 'infinite' })
  await client.cancelQueries({ queryKey })
  client.setQueriesData<InfiniteData<LogExportResultsResponse>>(
    { queryKey },
    (data) =>
      data && {
        ...data,
        pages: data.pages.map((page) => ({
          ...page,
          results: page.results.filter((result) => result.task_id !== taskId),
        })),
      },
  )
}

async function markLatestTaskStale(client: QueryClient, key: QueryKey) {
  await client.cancelQueries({ queryKey: key, exact: true })
  return invalidateQueryKeys(client, [key], { exact: true, refetchType: 'none' })
}

export function logDeletionMutationPolicies<Scope>(
  latestKey: (params: Scope) => QueryKey,
  statusKey: (
    params: Scope & { task_id: string },
  ) => DataTag<QueryKey, LogDeletionTaskResponse, unknown>,
) {
  return {
    post: {
      mutationOptions: {
        // The result observer refreshes logs and history once deletion finishes.
        meta: { invalidate: false } as const,
        onSuccess: (
          _created: unknown,
          { params }: { params: Scope },
          _context: unknown,
          { client }: MutationFunctionContext,
        ) => markLatestTaskStale(client, latestKey(params)),
      },
    },
    byTaskId: { cancel: { post: logDeletionCancelPolicy(statusKey) } },
  }
}

function logDeletionCancelPolicy<Params>(
  statusKey: (params: Params) => DataTag<QueryKey, LogDeletionTaskResponse, unknown>,
) {
  return {
    mutationOptions: {
      meta: { invalidate: false } as const,
      onSettled: async (
        result: LogDeletionTaskResponse | undefined,
        _error: unknown,
        { params }: { params: Params },
        _context: unknown,
        { client }: MutationFunctionContext,
      ) => {
        const key = statusKey(params)
        if (!result) return invalidateQueryKeys(client, [key])
        // An older poll must not undo the stop request or replace a terminal result.
        await client.cancelQueries({ queryKey: key, exact: true })
        client.setQueryData(key, (previous) =>
          previous && previous.status !== 'pending' && previous.status !== 'processing'
            ? previous
            : result,
        )
      },
    },
  }
}

export function logExportMutationPolicies<Scope>(
  query: RouterUtils<ConsoleClient>,
  latestKey: (params: Scope) => QueryKey,
  statusKey: (params: Scope & { task_id: string }) => QueryKey,
) {
  type ExportInput = { params: Scope }
  type TaskInput = { params: Scope & { task_id: string } }
  const meta = { invalidate: false } as const

  return {
    post: {
      mutationOptions: {
        meta,
        onSuccess: (
          _created: unknown,
          { params }: ExportInput,
          _result: unknown,
          { client }: MutationFunctionContext,
        ) => {
          refreshLogExportResults(query, client)
          return markLatestTaskStale(client, latestKey(params))
        },
        onError: (
          _error: unknown,
          { params }: ExportInput,
          _result: unknown,
          { client }: MutationFunctionContext,
        ) => {
          refreshLogExportResults(query, client)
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
              canceled: unknown,
              _error: unknown,
              { params }: TaskInput,
              _result: unknown,
              { client }: MutationFunctionContext,
            ) => {
              refreshLogExportResults(query, client)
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
      downloadUrl: {
        post: {
          mutationOptions: {
            meta: { readOnly: true, invalidate: false } as const,
          },
        },
      },
      put: {
        mutationOptions: {
          meta,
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
