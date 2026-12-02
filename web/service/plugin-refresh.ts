import type { ModelType } from '@dify/contracts/api/console/workspaces/types.gen'
import type { QueryClient, QueryKey } from '@tanstack/react-query'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'

export type PluginRefreshTarget = {
  category: PluginCategoryEnum
}

const SYSTEM_MODEL_TYPES: readonly ModelType[] = [
  'llm',
  'text-embedding',
  'rerank',
  'speech2text',
  'tts',
]

const getBuiltInToolKeys = (): QueryKey[] => [
  consoleQuery.workspaces.current.tools.builtin.get.queryKey(),
  consoleQuery.workspaces.current.toolProvider.builtin.byProvider.tools.get.key(),
]

export const invalidateInstalledPluginList = (
  queryClient: QueryClient,
  category?: PluginCategoryEnum,
): Promise<void> => {
  // Plugin installs and updates can change a provider's actions and their parameter schemas.
  const builtInToolKeys = getBuiltInToolKeys()
  if (category) {
    const keys: QueryKey[] = [
      consoleQuery.workspaces.current.plugin.byCategory.list.get.key({
        type: 'infinite',
        input: { params: { category } },
      }),
      consoleQuery.workspaces.current.plugin.installedIds.get.key({
        type: 'query',
        input: { query: { category } },
      }),
      ...(category === PluginCategoryEnum.tool ? builtInToolKeys : []),
    ]

    return invalidateQueryKeys(queryClient, keys).then(() => undefined)
  }

  return invalidateQueryKeys(queryClient, [
    consoleQuery.workspaces.current.plugin.list.get.key(),
    consoleQuery.workspaces.current.plugin.byCategory.list.get.key(),
    consoleQuery.workspaces.current.plugin.installedIds.get.key(),
    ...builtInToolKeys,
  ]).then(() => undefined)
}

export const refreshPluginList = (
  queryClient: QueryClient,
  manifest?: PluginRefreshTarget | null,
  refreshAllType?: boolean,
): void => {
  // Installed plugin lists
  if (refreshAllType || !manifest) void invalidateInstalledPluginList(queryClient)
  else void invalidateInstalledPluginList(queryClient, manifest.category)

  const queryKeys: QueryKey[] = [
    consoleQuery.workspaces.current.plugin.list.installations.ids.post.key(),
    consoleQuery.workspaces.current.plugin.list.latestVersions.post.key(),
  ]

  // Tool page, tool select
  if ((manifest && PluginCategoryEnum.tool.includes(manifest.category)) || refreshAllType) {
    queryKeys.push(
      consoleQuery.workspaces.current.toolProviders.get.key(),
      consoleQuery.workspaces.current.tools.builtin.get.queryKey(),
      consoleQuery.rag.pipelines.recommendedPlugins.get.queryKey({
        input: { query: { type: 'tool' } },
      }),
    )
    // TODO: refresh the suggested marketplace tools (useMarketplacePlugins in marketplace/query.ts).
  }

  if ((manifest && PluginCategoryEnum.trigger.includes(manifest.category)) || refreshAllType)
    queryKeys.push(consoleQuery.workspaces.current.triggers.get.queryKey({ input: {} }))

  if ((manifest && PluginCategoryEnum.datasource.includes(manifest.category)) || refreshAllType) {
    queryKeys.push(
      consoleQuery.rag.pipelines.datasourcePlugins.get.key(),
      consoleQuery.auth.plugin.datasource.list.get.queryKey(),
    )
  }

  // Model select
  if ((manifest && PluginCategoryEnum.model.includes(manifest.category)) || refreshAllType) {
    queryKeys.push(
      consoleQuery.workspaces.current.modelProviders.summary.get.key(),
      consoleQuery.workspaces.current.modelProviders.get.key(),
    )
    SYSTEM_MODEL_TYPES.forEach((type) => {
      queryKeys.push(
        consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryKey({
          input: { params: { model_type: type } },
        }),
        consoleQuery.workspaces.current.defaultModel.get.queryKey({
          input: { query: { model_type: type } },
        }),
      )
    })
  }

  // Agent select
  if ((manifest && PluginCategoryEnum.agent.includes(manifest.category)) || refreshAllType) {
    queryKeys.push(
      consoleQuery.workspaces.current.agentProviders.get.key(),
      consoleQuery.workspaces.current.agentProvider.byProviderName.get.key(),
    )
  }

  void invalidateQueryKeys(queryClient, queryKeys)
}
