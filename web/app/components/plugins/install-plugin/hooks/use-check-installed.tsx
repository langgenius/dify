import type { VersionInfo } from '../../types'
import { useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'
import { installedPluginsByIdsQueryOptions } from '@/service/plugin-list-queries'

type Props = {
  pluginIds: string[]
  enabled: boolean
}
const useCheckInstalled = (props: Props) => {
  const { data, isLoading, error } = useQuery(installedPluginsByIdsQueryOptions(props))

  const installedInfo = useMemo(() => {
    if (!data) return undefined

    const res: Record<string, VersionInfo> = {}
    data?.plugins.forEach((plugin) => {
      res[plugin.plugin_id] = {
        installedId: plugin.id,
        installedVersion: plugin.declaration.version,
        uniqueIdentifier: plugin.plugin_unique_identifier,
      }
    })
    return res
  }, [data])
  return {
    installedInfo,
    isLoading,
    error,
  }
}

/** The installed version of the plugin that a package identifier, `<plugin id>:<version>@<hash>`, belongs to. */
export function useInstalledPlugin(uniqueIdentifier: string) {
  const pluginId = uniqueIdentifier.split(':')[0]!
  const { installedInfo, isLoading } = useCheckInstalled({
    pluginIds: [pluginId],
    enabled: !!pluginId,
  })
  return { installedPlugin: installedInfo?.[pluginId], isLoading }
}

export default useCheckInstalled
