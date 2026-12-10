import { useQueryClient } from '@tanstack/react-query'
import { useCallback } from 'react'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'

export const useDataSourceAuthUpdate = ({
  pluginId,
  provider,
}: {
  pluginId: string
  provider: string
}) => {
  const queryClient = useQueryClient()
  const handleAuthUpdate = useCallback(() => {
    void invalidateQueryKeys(queryClient, [
      consoleQuery.auth.plugin.datasource.list.get.queryKey(),
      consoleQuery.auth.plugin.datasource.defaultList.get.queryKey(),
      consoleQuery.rag.pipelines.datasourcePlugins.get.key(),
      consoleQuery.auth.plugin.datasource.byProviderId.get.queryKey({
        input: { params: { provider_id: `${pluginId}/${provider}` } },
      }),
    ])
  }, [pluginId, provider, queryClient])

  return {
    handleAuthUpdate,
  }
}
