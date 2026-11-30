'use client'
import type {
  Dependency,
  GitHubItemAndMarketPlaceDependency,
  PackageDependency,
} from '../../../types'
import type { useInstallMultiState } from './hooks/use-install-multi-state'
import * as React from 'react'
import LoadingError from '../../base/loading-error'
import GithubItem from '../item/github-item'
import MarketplaceItem from '../item/marketplace-item'
import PackageItem from '../item/package-item'
import { getPluginKey } from './hooks/use-install-multi-state'

type InstallMultiState = ReturnType<typeof useInstallMultiState>

type Props = Readonly<{
  allPlugins: Dependency[]
  plugins: InstallMultiState['plugins']
  errorIndexes: InstallMultiState['errorIndexes']
  getVersionInfo: InstallMultiState['getVersionInfo']
  onGitHubPluginFetched: InstallMultiState['handleGitHubPluginFetched']
  onGitHubPluginFetchError: InstallMultiState['handleGitHubPluginFetchError']
  isFromMarketPlace?: boolean
}>

const InstallByDSLList = ({
  allPlugins,
  plugins,
  errorIndexes,
  getVersionInfo,
  onGitHubPluginFetched,
  onGitHubPluginFetchError,
  isFromMarketPlace,
}: Props) => {
  return (
    <>
      {allPlugins.map((d, index) => {
        if (errorIndexes.includes(index)) return <LoadingError key={index} />

        const plugin = plugins[index]
        const value = String(index)
        const versionInfo = getVersionInfo(getPluginKey(plugin))

        if (d.type === 'github') {
          return (
            <GithubItem
              key={index}
              value={value}
              dependency={d as GitHubItemAndMarketPlaceDependency}
              onFetchedPayload={onGitHubPluginFetched(index)}
              onFetchError={onGitHubPluginFetchError(index)}
              versionInfo={versionInfo}
            />
          )
        }

        if (d.type === 'marketplace') {
          return (
            <MarketplaceItem
              key={index}
              value={value}
              payload={plugin}
              version={
                (d as GitHubItemAndMarketPlaceDependency).value.version! || plugin?.version || ''
              }
              versionInfo={versionInfo}
            />
          )
        }

        return (
          <PackageItem
            key={index}
            value={value}
            payload={d as PackageDependency}
            isFromMarketPlace={isFromMarketPlace}
            versionInfo={versionInfo}
          />
        )
      })}
    </>
  )
}
export default InstallByDSLList
