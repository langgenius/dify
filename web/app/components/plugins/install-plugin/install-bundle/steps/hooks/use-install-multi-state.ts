import type {
  Dependency,
  GitHubItemAndMarketPlaceDependency,
  PackageDependency,
  Plugin,
} from '@/app/components/plugins/types'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useCallback, useMemo, useState } from 'react'
import useCheckInstalled from '@/app/components/plugins/install-plugin/hooks/use-check-installed'
import { pluginInstallLimit } from '@/app/components/plugins/install-plugin/hooks/use-install-plugin-limit'
import {
  getMarketplaceReleaseIcons,
  pluginManifestToCardPluginProps,
} from '@/app/components/plugins/install-plugin/utils'
import { toPluginCard } from '@/app/components/plugins/marketplace/plugin-card-adapter'
import { usePluginAccess } from '@/app/components/plugins/plugin-access'
import { usePluginInstallAccess } from '@/app/components/plugins/plugin-page/install-sources'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { marketplacePluginsByInfoQueryOptions } from '@/service/plugin-list-queries'

type UseInstallMultiStateParams = {
  allPlugins: Dependency[]
  isFromMarketPlace?: boolean
}

type MarketplacePluginInfo = {
  organization: string
  plugin: string
  version?: string
}

type MarketplaceRequest = {
  dslIndex: number
  dependency: GitHubItemAndMarketPlaceDependency
  info: MarketplacePluginInfo
}

export function getPluginKey(plugin: Plugin | undefined): string {
  return `${plugin?.org || plugin?.author}/${plugin?.name}`
}

function parseMarketplaceIdentifier(identifier?: string): MarketplacePluginInfo | null {
  if (!identifier) return null

  const withoutHash = identifier.split('@')[0]
  const [organization, nameAndVersionPart] = withoutHash!.split('/')
  if (!organization || !nameAndVersionPart) return null

  const [plugin, version] = nameAndVersionPart.split(':')
  if (!plugin) return null

  return { organization, plugin, version }
}

function getMarketplacePluginInfo(
  value: GitHubItemAndMarketPlaceDependency['value'],
): MarketplacePluginInfo | null {
  const parsedInfo = parseMarketplaceIdentifier(
    value.marketplace_plugin_unique_identifier || value.plugin_unique_identifier,
  )
  if (parsedInfo) return parsedInfo

  if (!value.organization || !value.plugin) return null

  return {
    organization: value.organization,
    plugin: value.plugin,
    version: value.version,
  }
}

function initPluginsFromDependencies(
  allPlugins: Dependency[],
  isFromMarketPlace: boolean,
): (Plugin | undefined)[] {
  if (!allPlugins.some((d) => d.type === 'package')) return []

  return allPlugins.map((d) => {
    if (d.type !== 'package') return undefined
    const { manifest, unique_identifier } = (d as PackageDependency).value
    const plugin = pluginManifestToCardPluginProps(manifest)
    return {
      ...plugin,
      plugin_id: unique_identifier,
      ...(isFromMarketPlace && getMarketplaceReleaseIcons(plugin)),
    }
  })
}

export function useInstallMultiState({
  allPlugins,
  isFromMarketPlace = false,
}: UseInstallMultiStateParams) {
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const { github: canInstallGitHub } = usePluginInstallAccess()
  const { canInstall, canReplaceWithPackage, canUpdate, canUpdateFromGitHub, isInstallPending } =
    usePluginAccess()

  // Marketplace plugins filtering and index mapping
  const marketplacePlugins = useMemo(
    () =>
      allPlugins.filter((d): d is GitHubItemAndMarketPlaceDependency => d.type === 'marketplace'),
    [allPlugins],
  )

  const marketPlaceInDSLIndex = useMemo(() => {
    return allPlugins.reduce<number[]>((acc, d, index) => {
      if (d.type === 'marketplace') acc.push(index)
      return acc
    }, [])
  }, [allPlugins])

  const { marketplaceRequests, invalidMarketplaceIndexes } = useMemo(() => {
    return marketplacePlugins.reduce<{
      marketplaceRequests: MarketplaceRequest[]
      invalidMarketplaceIndexes: number[]
    }>(
      (acc, dependency, marketplaceIndex) => {
        const dslIndex = marketPlaceInDSLIndex[marketplaceIndex]
        if (dslIndex === undefined) return acc

        const marketplaceInfo = getMarketplacePluginInfo(dependency.value)
        if (!marketplaceInfo) acc.invalidMarketplaceIndexes.push(dslIndex)
        else acc.marketplaceRequests.push({ dslIndex, dependency, info: marketplaceInfo })

        return acc
      },
      {
        marketplaceRequests: [],
        invalidMarketplaceIndexes: [],
      },
    )
  }, [marketPlaceInDSLIndex, marketplacePlugins])

  // Marketplace data fetching: by normalized marketplace info
  const {
    isLoading: isFetchingById,
    data: infoGetById,
    error: infoByIdError,
  } = useQuery(
    marketplacePluginsByInfoQueryOptions(marketplaceRequests.map((request) => request.info)),
  )

  // Derive marketplace plugin data and errors from API responses
  const { marketplacePluginMap, marketplaceErrorIndexes } = useMemo(() => {
    const pluginMap = new Map<number, Plugin>()
    const errorSet = new Set<number>(invalidMarketplaceIndexes)

    // Process "by ID" response
    if (!isFetchingById && infoGetById?.data.list) {
      const payloads = infoGetById.data.list
      const releaseIds = payloads.flatMap(({ version }) =>
        version?.unique_identifier ? [version.unique_identifier] : [],
      )
      marketplaceRequests.forEach((request) => {
        const { organization, plugin, version } = request.info
        const pluginId = `${organization}/${plugin}`
        const requestedId =
          request.dependency.value.marketplace_plugin_unique_identifier ||
          request.dependency.value.plugin_unique_identifier
        const row = payloads.find((entry) => entry.plugin.plugin_id === pluginId)
        const matchesRequest = (id: string) => {
          if (requestedId?.includes('@')) return id === requestedId
          if (!version) return id === row?.plugin.latest_package_identifier
          return id.split('@')[0] === `${pluginId}:${version}`
        }
        let identifier = releaseIds.find(matchesRequest)
        if (row && !identifier && !row.version?.unique_identifier) {
          const latest = row.plugin.latest_package_identifier
          if (latest && matchesRequest(latest)) identifier = latest
          else if (requestedId?.includes('@')) identifier = requestedId
        }
        if (row && identifier) {
          pluginMap.set(
            request.dslIndex,
            toPluginCard({
              ...row.plugin,
              from: request.dependency.type,
              plugin_unique_identifier: identifier,
              version: version || row.plugin.version || row.plugin.latest_version,
            }),
          )
        } else {
          errorSet.add(request.dslIndex)
        }
      })
    }

    // Mark all marketplace indexes as errors on fetch failure
    if (infoByIdError) marketPlaceInDSLIndex.forEach((index) => errorSet.add(index))

    return { marketplacePluginMap: pluginMap, marketplaceErrorIndexes: errorSet }
  }, [
    invalidMarketplaceIndexes,
    isFetchingById,
    infoGetById,
    infoByIdError,
    marketPlaceInDSLIndex,
    marketplaceRequests,
  ])

  // GitHub-fetched plugins and errors (imperative state from child callbacks)
  const [githubPluginMap, setGithubPluginMap] = useState<Map<number, Plugin>>(() => new Map())
  const [githubErrorIndexes, setGithubErrorIndexes] = useState<number[]>([])

  // Merge all plugin sources into a single array
  const plugins = useMemo(() => {
    const initial = initPluginsFromDependencies(allPlugins, isFromMarketPlace)
    const result: (Plugin | undefined)[] = allPlugins.map((_, i) => initial[i])
    marketplacePluginMap.forEach((plugin, index) => {
      result[index] = plugin
    })
    if (canInstallGitHub) {
      githubPluginMap.forEach((plugin, index) => {
        result[index] = plugin
      })
    }
    return result
  }, [allPlugins, marketplacePluginMap, githubPluginMap, canInstallGitHub, isFromMarketPlace])

  // Merge all error sources
  const errorIndexes = useMemo(() => {
    if (!canInstallGitHub) return [...marketplaceErrorIndexes]
    return [
      ...new Set([
        ...marketplaceErrorIndexes,
        ...githubErrorIndexes.filter((index) => !githubPluginMap.has(index)),
      ]),
    ]
  }, [marketplaceErrorIndexes, githubErrorIndexes, githubPluginMap, canInstallGitHub])

  // Restricted GitHub rows never fetch metadata and must not block the other sources.
  const pluginIds = plugins.flatMap((plugin) => (plugin ? [getPluginKey(plugin)] : []))
  const expectedCount = canInstallGitHub
    ? allPlugins.length
    : allPlugins.filter((dependency) => dependency.type !== 'github').length
  const isLoadedAllData = pluginIds.length + errorIndexes.length === expectedCount

  const { installedInfo } = useCheckInstalled({
    pluginIds,
    enabled: isLoadedAllData && pluginIds.length > 0,
  })

  // Callback: handle GitHub plugin fetch success
  const handleGitHubPluginFetched = useCallback((index: number) => {
    return (p: Plugin) => {
      setGithubPluginMap((prev) => new Map(prev).set(index, p))
    }
  }, [])

  // Callback: handle GitHub plugin fetch error
  const handleGitHubPluginFetchError = useCallback((index: number) => {
    return () => {
      setGithubErrorIndexes((prev) => [...prev, index])
    }
  }, [])

  // Callback: get version info for a plugin by its key
  const getVersionInfo = useCallback(
    (pluginId: string) => {
      const pluginDetail = installedInfo?.[pluginId]
      return {
        hasInstalled: !!pluginDetail,
        installedVersion: pluginDetail?.installedVersion,
        toInstallVersion: '',
      }
    },
    [installedInfo],
  )

  // What the member may do is only known together with what is installed.
  const isReady = isLoadedAllData && installedInfo !== undefined && !isInstallPending
  const mayReplace = {
    marketplace: canUpdate,
    github: canUpdateFromGitHub,
    package: canReplaceWithPackage,
  }
  const installableIndexes = plugins.flatMap((plugin, index) => {
    if (!plugin || !pluginInstallLimit(plugin, systemFeatures).canInstall) return []
    const isAllowed = installedInfo?.[getPluginKey(plugin)]
      ? mayReplace[allPlugins[index]!.type]
      : canInstall
    return !isReady || isAllowed ? [index] : []
  })

  return {
    plugins,
    errorIndexes,
    handleGitHubPluginFetched,
    handleGitHubPluginFetchError,
    getVersionInfo,
    installableIndexes,
    installedInfo: isReady ? installedInfo : undefined,
    isLoadedAllData,
  }
}
