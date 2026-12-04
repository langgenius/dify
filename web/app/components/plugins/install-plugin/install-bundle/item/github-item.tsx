'use client'
import type { FC } from 'react'
import type { GitHubItemAndMarketPlaceDependency, Plugin, VersionProps } from '../../../types'
import { useQuery } from '@tanstack/react-query'
import * as React from 'react'
import { useEffect, useEffectEvent, useMemo } from 'react'
import { consoleQuery } from '@/service/console'
import Loading from '../../base/loading'
import { pluginDeclarationToCardPluginProps } from '../../utils'
import LoadedItem from './loaded-item'

type Props = Readonly<{
  value: React.ComponentProps<typeof LoadedItem>['value']
  dependency: GitHubItemAndMarketPlaceDependency
  versionInfo: VersionProps
  onFetchedPayload: (payload: Plugin) => void
  onFetchError: () => void
}>

const Item: FC<Props> = ({ value, dependency, versionInfo, onFetchedPayload, onFetchError }) => {
  const info = dependency.value
  const { data, error } = useQuery(
    consoleQuery.workspaces.current.plugin.upload.github.post.queryOptions({
      input: {
        body: {
          repo: info.repo!,
          version: info.release! || info.version!,
          package: info.packages! || info.package!,
        },
      },
      retry: 0,
    }),
  )
  const fetchedPayload = useMemo<Plugin | null>(
    () => (data ? pluginDeclarationToCardPluginProps(data.manifest, data.unique_identifier) : null),
    [data],
  )
  const payload = useMemo<Plugin | null>(
    () => fetchedPayload && { ...fetchedPayload, from: dependency.type },
    [fetchedPayload, dependency.type],
  )
  const notifyFetchedPayload = useEffectEvent((resolvedPayload: Plugin) => {
    onFetchedPayload(resolvedPayload)
  })
  const notifyFetchError = useEffectEvent(() => {
    onFetchError()
  })
  // The bundle installer collects each resolved package.
  useEffect(() => {
    if (fetchedPayload) notifyFetchedPayload(fetchedPayload)
  }, [fetchedPayload])
  useEffect(() => {
    if (error) notifyFetchError()
  }, [error])
  if (!payload) return <Loading />
  return <LoadedItem payload={payload} versionInfo={versionInfo} value={value} />
}
export default React.memo(Item)
