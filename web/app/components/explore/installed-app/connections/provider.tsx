'use client'

import type {
  InstalledAppParametersResponse,
  InstalledConnectionPreflightPayload,
} from '@dify/contracts/api/console/installed-apps/types.gen'
import type { RefetchOptions } from '@tanstack/react-query'
import type { PropsWithChildren } from 'react'
import {
  skipToken,
  useInfiniteQuery,
  useIsMutating,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { consoleQuery } from '@/service/console'
import { installedAppConnectionConfigurationKey } from '@/service/console/installed-app-connection-key'
import { InstalledAppConnectionsContext } from './use-installed-app-connections'

type Props = PropsWithChildren<{
  installedAppId: string
  conversationId?: string
  selectionSession?: number
}>

function useConnectionData({
  installedAppId,
  conversationId,
  selectionSession = 0,
  parameters,
  parametersError,
  reloadParameters,
}: Omit<Props, 'children'> & {
  parameters?: InstalledAppParametersResponse
  parametersError: Error | null
  reloadParameters: () => void
}) {
  const scope = JSON.stringify([
    installedAppId,
    conversationId,
    parameters?.connection_revision,
    selectionSession,
  ])
  const activeScopeRef = useRef<string | null>(scope)
  useEffect(() => {
    activeScopeRef.current = scope
    return () => {
      activeScopeRef.current = null
    }
  }, [scope])
  const params = { installed_app_id: installedAppId }
  const api = consoleQuery.installedApps.byInstalledAppId.connections
  const requirements = parameters?.connection_requirements ?? []
  const required = Boolean(parameters?.requires_end_user_connections)
  const revision = parameters?.connection_revision
  const enabled = required && requirements.length > 0 && !!revision
  const configurationInput = { params, query: { conversation_id: conversationId } }
  const configuration = useQuery(
    api.configuration.get.queryOptions({
      input: enabled ? configurationInput : skipToken,
      queryKey: installedAppConnectionConfigurationKey(
        api.configuration.get,
        configurationInput,
        revision,
      ),
      meta: { errorToast: false },
      retry: false,
    }),
  )
  const list = useInfiniteQuery(
    api.get.infiniteOptions({
      input: enabled
        ? (cursor: string | undefined) => ({ params, query: { limit: 100, cursor } })
        : skipToken,
      initialPageParam: undefined as string | undefined,
      queryKey: [
        ...api.get.key({ type: 'infinite', input: { params, query: { limit: 100 } } }),
        revision,
      ],
      getNextPageParam: (page, _pages, cursor, cursors) => {
        const next = page.has_more ? page.next_cursor : null
        return next && next !== cursor && !cursors.includes(next) ? next : undefined
      },
      meta: { errorToast: false },
      retry: false,
    }),
  )
  const { hasNextPage, isFetching, isError, fetchNextPage } = list
  useEffect(() => {
    if (hasNextPage && !isFetching && !isError) void fetchNextPage()
  }, [hasNextPage, isFetching, isError, fetchNextPage])
  const credentials = list.data?.pages.flatMap((page) => page.data) ?? []
  const selections: Record<string, string | null> = Object.fromEntries(
    requirements.map(({ node_id }) => [
      node_id,
      configuration.data?.connections[node_id]?.id ?? null,
    ]),
  )
  const body: InstalledConnectionPreflightPayload | null = revision
    ? {
        connection_revision: revision,
        connections: selections,
        ...(conversationId ? { conversation_id: conversationId } : {}),
      }
    : null
  // Unsent chats share a saved configuration across selection sessions.
  const mutationKey = [...api.configuration.put.mutationKey(), installedAppId, conversationId ?? '']
  const saveFilter = { mutationKey, exact: true }
  const queryClient = useQueryClient()
  const saving = useIsMutating(saveFilter) > 0
  const save = useMutation(
    api.configuration.put.mutationOptions({
      mutationKey,
      meta: { errorToast: false },
      onMutate: () => scope,
    }),
  )
  const preflightInput = body ? { params, body } : skipToken
  const check = useQuery(
    api.preflight.post.queryOptions({
      input: preflightInput,
      queryKey: [
        ...api.preflight.post.queryKey({ input: preflightInput }),
        configuration.dataUpdatedAt,
        selectionSession,
      ],
      enabled:
        enabled &&
        configuration.isSuccess &&
        !configuration.isFetching &&
        list.isSuccess &&
        !list.hasNextPage &&
        !saving,
      meta: { errorToast: false },
      retry: false,
      refetchOnWindowFocus: false,
      refetchOnReconnect: false,
      staleTime: Infinity,
      gcTime: 0,
    }),
  )
  const checking = check.isFetching
  const preflight = !saving && !checking && !check.error ? (check.data ?? null) : null
  const ready =
    preflight?.ready === true &&
    preflight.connections.length === requirements.length &&
    requirements.every(({ node_id }) =>
      preflight.connections.some(
        (item) =>
          item.node_id === node_id &&
          item.status === 'connected' &&
          !!selections[node_id] &&
          item.connection_id === selections[node_id],
      ),
    )
  const error =
    parametersError ??
    configuration.error ??
    list.error ??
    (save.context === scope ? save.error : null) ??
    check.error
  let status: 'inactive' | 'loading' | 'error' | 'ready'
  if (error) status = 'error'
  else if (!parameters) status = 'loading'
  else if (!required) status = 'inactive'
  else if (!enabled || configuration.isPending || list.isPending || list.hasNextPage)
    status = 'loading'
  else status = 'ready'
  const canConfirm =
    status === 'ready' &&
    ready &&
    !saving &&
    !checking &&
    !configuration.isFetching &&
    !list.isFetching
  const canRun =
    status === 'inactive' || (canConfirm && !configuration.data?.reauthorization_required)
  return {
    installedAppId,
    isCurrentSession: () => activeScopeRef.current === scope,
    status,
    error,
    canRun,
    canConfirm,
    confirmSelection: async () => {
      if (!body || !canConfirm || queryClient.isMutating(saveFilter)) return false
      try {
        await save.mutateAsync({ params, body })
        if (activeScopeRef.current !== scope) return false
        const refreshed = await configuration.refetch()
        return (
          activeScopeRef.current === scope && refreshed.data?.reauthorization_required === false
        )
      } catch {
        return false
      }
    },
    runConfiguration: canRun && required && body ? body : null,
    requirements,
    credentials,
    preflight,
    selections,
    isMutating: saving || list.isFetching,
    checking,
    warningCount: requirements.filter(
      ({ node_id }) =>
        !selections[node_id] ||
        preflight?.connections.some(
          (item) => item.node_id === node_id && item.status !== 'connected',
        ),
    ).length,
    onSelect: async (nodeId: string, credentialId: string) => {
      if (!body || saving || configuration.isFetching || status !== 'ready') return
      const requirement = requirements.find((item) => item.node_id === nodeId)
      let credential = credentials.find((item) => item.id === credentialId)
      if (!credential) {
        let refreshed = await list.refetch()
        while (refreshed.data && !refreshed.isError && activeScopeRef.current === scope) {
          const lastPage = refreshed.data.pages.at(-1)
          const nextCursor = lastPage?.has_more ? lastPage.next_cursor : null
          if (!nextCursor || refreshed.data.pageParams.includes(nextCursor)) break
          refreshed = await list.fetchNextPage()
        }
        if (activeScopeRef.current !== scope || refreshed.isError) return
        credential = refreshed.data?.pages
          .flatMap((page) => page.data)
          .find((item) => item.id === credentialId)
      }
      if (
        !requirement ||
        !credential ||
        credential.provider !== requirement.provider ||
        !requirement.allowed_credential_types.includes(credential.credential_type)
      )
        return
      if (queryClient.isMutating(saveFilter)) return
      save.mutate({
        params,
        body: { ...body, connections: { ...selections, [nodeId]: credentialId } },
      })
    },
    retry: (options?: RefetchOptions) => {
      save.reset()
      reloadParameters()
      if (enabled) {
        return Promise.all([
          configuration.refetch(options),
          list.refetch(options),
          check.refetch(options),
        ])
      }
    },
  }
}

export type InstalledAppConnectionsState = ReturnType<typeof useConnectionData>

export function InstalledAppConnectionsProvider({
  installedAppId,
  conversationId,
  selectionSession,
  children,
}: Props) {
  const parameters = useQuery(
    consoleQuery.installedApps.byInstalledAppId.parameters.get.queryOptions({
      input: { params: { installed_app_id: installedAppId } },
    }),
  )
  const state = useConnectionData({
    installedAppId,
    conversationId,
    selectionSession,
    parameters: parameters.data,
    parametersError: parameters.error,
    reloadParameters: () => {
      void parameters.refetch()
    },
  })
  return <InstalledAppConnectionsContext value={state}>{children}</InstalledAppConnectionsContext>
}
