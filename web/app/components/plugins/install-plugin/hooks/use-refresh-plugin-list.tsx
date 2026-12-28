import type {
  Plugin,
  PluginCategoryEnum,
  PluginDeclaration,
  PluginManifestInMarket,
} from '../../types'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback } from 'react'
import { refreshPluginList as refreshPluginListQueries } from '@/service/plugin-refresh'

type PluginCategoryPayload = {
  category: PluginCategoryEnum
}

const useRefreshPluginList = () => {
  const queryClient = useQueryClient()

  const refreshPluginList = useCallback(
    (
      manifest?: PluginManifestInMarket | Plugin | PluginDeclaration | PluginCategoryPayload | null,
      refreshAllType?: boolean,
    ) => {
      refreshPluginListQueries(queryClient, manifest, refreshAllType)
    },
    [queryClient],
  )

  return { refreshPluginList }
}

export default useRefreshPluginList
