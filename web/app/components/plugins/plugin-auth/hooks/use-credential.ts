import type { GetOauthPluginByProviderToolAuthorizationUrlData } from '@dify/contracts/api/console/oauth/types.gen'
import type {
  BuiltinToolAddPayload,
  BuiltinToolCredentialDeletePayload,
  BuiltinToolUpdatePayload,
  ToolOAuthCustomClientPayload,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { InvalidateOptions } from '@tanstack/react-query'
import type { PluginPayload } from '../types'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback } from 'react'
import { getToolListQueryKey } from '@/app/components/tools/utils/tool-list-query-key'
import { consoleQuery } from '@/service/console'
import { pluginCredentialInfoQueryOptions } from '@/service/plugin-credential-queries'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import { AuthCategory } from '../types'

async function dispatchByAuthCategory<TTool, TDatasource>(
  { category, provider }: PluginPayload,
  handlers: {
    onTool: (provider: string) => Promise<TTool>
    onDatasource: (providerId: string) => Promise<TDatasource>
  },
): Promise<TTool | TDatasource> {
  if (!provider) throw new Error('Credential provider is required')
  switch (category) {
    case AuthCategory.tool:
      return handlers.onTool(provider)
    case AuthCategory.datasource:
      return handlers.onDatasource(provider)
    default:
      throw new Error(`Unsupported credential category: ${category}`)
  }
}

export const useGetPluginCredentialInfoHook = (
  pluginPayload: PluginPayload,
  enable?: boolean,
  includeCredentialIds?: string[],
) => {
  return useQuery({
    ...pluginCredentialInfoQueryOptions(pluginPayload, {
      enabled: !!enable,
      includeCredentialIds: (includeCredentialIds ?? []).filter(Boolean),
    }),
    // Selecting another credential changes the key. Keep this provider's list meanwhile so the
    // controls built from it stay mounted; never show another provider's credentials.
    placeholderData: enable
      ? keepPreviousDataForKey(
          consoleQuery.workspaces.current.toolProvider.builtin.byProvider.credential.info.get.key({
            input: { params: { provider: pluginPayload.provider } },
          }),
        )
      : undefined,
  })
}

export const useDeletePluginCredentialHook = ({ category, provider }: PluginPayload) => {
  const { mutateAsync: deleteToolCredential, isPending: isToolPending } = useMutation(
    consoleQuery.workspaces.current.toolProvider.builtin.byProvider.delete.post.mutationOptions(),
  )
  const { mutateAsync: deleteDatasourceCredential, isPending: isDatasourcePending } = useMutation(
    consoleQuery.auth.plugin.datasource.byProviderId.delete.post.mutationOptions(),
  )
  const mutateAsync = (body: BuiltinToolCredentialDeletePayload) =>
    dispatchByAuthCategory(
      { category, provider },
      {
        onTool: (toolProvider) =>
          deleteToolCredential({ params: { provider: toolProvider }, body }),
        onDatasource: (providerId) =>
          deleteDatasourceCredential({ params: { provider_id: providerId }, body }),
      },
    )
  return { mutateAsync, isPending: isToolPending || isDatasourcePending }
}

export const useInvalidPluginCredentialInfoHook = (pluginPayload: PluginPayload) => {
  const { category = AuthCategory.tool, provider, providerType } = pluginPayload
  const queryClient = useQueryClient()
  const toolListQueryKey = getToolListQueryKey(providerType)

  return (options?: InvalidateOptions) => {
    if (toolListQueryKey) void invalidateQueryKeys(queryClient, [toolListQueryKey])
    if (category !== AuthCategory.tool) return
    return invalidateQueryKeys(
      queryClient,
      [
        consoleQuery.workspaces.current.toolProvider.builtin.byProvider.credential.info.get.key({
          input: { params: { provider } },
        }),
      ],
      options,
    ).then(() => {})
  }
}

export const useSetPluginDefaultCredentialHook = ({ category, provider }: PluginPayload) => {
  const { mutateAsync: setToolDefault, isPending: isToolPending } = useMutation(
    consoleQuery.workspaces.current.toolProvider.builtin.byProvider.defaultCredential.post.mutationOptions(),
  )
  const { mutateAsync: setDatasourceDefault, isPending: isDatasourcePending } = useMutation(
    consoleQuery.auth.plugin.datasource.byProviderId.default.post.mutationOptions(),
  )
  const mutateAsync = (id: string) =>
    dispatchByAuthCategory(
      { category, provider },
      {
        onTool: (toolProvider) =>
          setToolDefault({ params: { provider: toolProvider }, body: { id } }),
        onDatasource: (providerId) =>
          setDatasourceDefault({ params: { provider_id: providerId }, body: { id } }),
      },
    )
  return { mutateAsync, isPending: isToolPending || isDatasourcePending }
}

export const useAddPluginCredentialHook = ({ category, provider }: PluginPayload) => {
  const { mutateAsync: addToolCredential } = useMutation(
    consoleQuery.workspaces.current.toolProvider.builtin.byProvider.add.post.mutationOptions(),
  )
  const { mutateAsync: addDatasourceCredential } = useMutation(
    consoleQuery.auth.plugin.datasource.byProviderId.post.mutationOptions(),
  )
  const mutateAsync = useCallback(
    (body: BuiltinToolAddPayload) =>
      dispatchByAuthCategory(
        { category, provider },
        {
          onTool: (toolProvider) => addToolCredential({ params: { provider: toolProvider }, body }),
          onDatasource: (providerId) =>
            addDatasourceCredential({
              params: { provider_id: providerId },
              body: { credentials: body.credentials, name: body.name },
            }),
        },
      ),
    [category, provider, addToolCredential, addDatasourceCredential],
  )
  return { mutateAsync }
}

export const useUpdatePluginCredentialHook = ({ category, provider }: PluginPayload) => {
  const { mutateAsync: updateToolCredential, isPending: isToolPending } = useMutation(
    consoleQuery.workspaces.current.toolProvider.builtin.byProvider.update.post.mutationOptions(),
  )
  const { mutateAsync: updateDatasourceCredential, isPending: isDatasourcePending } = useMutation(
    consoleQuery.auth.plugin.datasource.byProviderId.update.post.mutationOptions(),
  )
  const mutateAsync = (body: BuiltinToolUpdatePayload) =>
    dispatchByAuthCategory(
      { category, provider },
      {
        onTool: (toolProvider) =>
          updateToolCredential({ params: { provider: toolProvider }, body }),
        onDatasource: (providerId) =>
          updateDatasourceCredential({ params: { provider_id: providerId }, body }),
      },
    )
  return { mutateAsync, isPending: isToolPending || isDatasourcePending }
}

export const useGetPluginOAuthUrlHook = ({ category, provider }: PluginPayload) => {
  const { mutateAsync: getToolUrl, isPending: isToolPending } = useMutation(
    consoleQuery.oauth.plugin.byProvider.tool.authorizationUrl.get.mutationOptions(),
  )
  const { mutateAsync: getDatasourceUrl, isPending: isDatasourcePending } = useMutation(
    consoleQuery.oauth.plugin.byProviderId.datasource.getAuthorizationUrl.get.mutationOptions(),
  )
  const mutateAsync = (query?: GetOauthPluginByProviderToolAuthorizationUrlData['query']) =>
    dispatchByAuthCategory(
      { category, provider },
      {
        onTool: (toolProvider) => getToolUrl({ params: { provider: toolProvider }, query }),
        onDatasource: (providerId) =>
          getDatasourceUrl({ params: { provider_id: providerId }, query }),
      },
    )
  return { mutateAsync, isPending: isToolPending || isDatasourcePending }
}

export const useSetPluginOAuthCustomClientHook = ({ category, provider }: PluginPayload) => {
  const { mutateAsync: setToolClient } = useMutation(
    consoleQuery.workspaces.current.toolProvider.builtin.byProvider.oauth.customClient.post.mutationOptions(),
  )
  const { mutateAsync: setDatasourceClient } = useMutation(
    consoleQuery.auth.plugin.datasource.byProviderId.customClient.post.mutationOptions(),
  )
  const mutateAsync = useCallback(
    (body: ToolOAuthCustomClientPayload) =>
      dispatchByAuthCategory(
        { category, provider },
        {
          onTool: (toolProvider) => setToolClient({ params: { provider: toolProvider }, body }),
          onDatasource: (providerId) =>
            setDatasourceClient({ params: { provider_id: providerId }, body }),
        },
      ),
    [category, provider, setToolClient, setDatasourceClient],
  )
  return { mutateAsync }
}

export const useDeletePluginOAuthCustomClientHook = ({ category, provider }: PluginPayload) => {
  const { mutateAsync: deleteToolClient } = useMutation(
    consoleQuery.workspaces.current.toolProvider.builtin.byProvider.oauth.customClient.delete.mutationOptions(),
  )
  const { mutateAsync: deleteDatasourceClient } = useMutation(
    consoleQuery.auth.plugin.datasource.byProviderId.customClient.delete.mutationOptions(),
  )
  const mutateAsync = useCallback(
    () =>
      dispatchByAuthCategory(
        { category, provider },
        {
          onTool: (toolProvider) => deleteToolClient({ params: { provider: toolProvider } }),
          onDatasource: (providerId) =>
            deleteDatasourceClient({ params: { provider_id: providerId } }),
        },
      ),
    [category, provider, deleteToolClient, deleteDatasourceClient],
  )
  return { mutateAsync }
}
