import type { QueryKey } from '@tanstack/react-query'
import type { Plugin, PluginDeclaration, PluginManifestInMarket } from '../../types'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback } from 'react'
import { ModelTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { useInvalidateDefaultModel } from '@/app/components/header/account-setting/model-provider-page/hooks'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { useInvalidateInstalledPluginList } from '@/service/use-plugins'
import { PluginCategoryEnum } from '../../types'

type PluginCategoryPayload = {
  category: PluginCategoryEnum
}

const SYSTEM_MODEL_TYPES = [
  ModelTypeEnum.textGeneration,
  ModelTypeEnum.textEmbedding,
  ModelTypeEnum.rerank,
  ModelTypeEnum.speech2text,
  ModelTypeEnum.tts,
]

const useRefreshPluginList = () => {
  const invalidateInstalledPluginList = useInvalidateInstalledPluginList()
  const invalidateDefaultModel = useInvalidateDefaultModel()
  const queryClient = useQueryClient()

  const refreshPluginList = useCallback(
    (
      manifest?: PluginManifestInMarket | Plugin | PluginDeclaration | PluginCategoryPayload | null,
      refreshAllType?: boolean,
    ) => {
      // installed list
      if (refreshAllType || !manifest) void invalidateInstalledPluginList()
      else void invalidateInstalledPluginList(manifest.category)

      const queryKeys: QueryKey[] = [
        consoleQuery.workspaces.current.plugin.list.installations.ids.post.key(),
        consoleQuery.workspaces.current.plugin.list.latestVersions.post.key(),
      ]

      // tool page, tool select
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

      if ((manifest && PluginCategoryEnum.trigger.includes(manifest.category)) || refreshAllType) {
        queryKeys.push(consoleQuery.workspaces.current.triggers.get.queryKey({ input: {} }))
      }

      if (
        (manifest && PluginCategoryEnum.datasource.includes(manifest.category)) ||
        refreshAllType
      ) {
        queryKeys.push(
          consoleQuery.rag.pipelines.datasourcePlugins.get.key(),
          consoleQuery.auth.plugin.datasource.list.get.queryKey(),
        )
      }

      // model select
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
          )
          invalidateDefaultModel(type)
        })
      }

      // agent select
      if ((manifest && PluginCategoryEnum.agent.includes(manifest.category)) || refreshAllType) {
        queryKeys.push(
          consoleQuery.workspaces.current.agentProviders.get.key(),
          consoleQuery.workspaces.current.agentProvider.byProviderName.get.key(),
        )
      }

      void invalidateQueryKeys(queryClient, queryKeys)
    },
    [invalidateDefaultModel, invalidateInstalledPluginList, queryClient],
  )

  return { refreshPluginList }
}

export default useRefreshPluginList
