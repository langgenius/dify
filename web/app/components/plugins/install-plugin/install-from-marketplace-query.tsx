'use client'

import type { PluginCategoryEnum, PluginManifestInMarket } from '../types'
import type { UseInstallFromMarketplaceQueryOptions } from './hooks/use-install-from-marketplace-query'
import { useState } from 'react'
import { useInstallFromMarketplaceQuery as useInstallFromMarketplaceQueryHook } from './hooks/use-install-from-marketplace-query'
import InstallFromMarketplace from './install-from-marketplace'

type InstallFromMarketplaceQueryProps = UseInstallFromMarketplaceQueryOptions & {
  installContextCategory?: PluginCategoryEnum
}

const InstallFromMarketplaceQuery = ({
  installContextCategory,
  ...options
}: InstallFromMarketplaceQueryProps) => {
  const {
    bundleInfo,
    dependencies,
    hideInstallFromMarketplace,
    isShowInstallFromMarketplace,
    marketplaceInstall,
  } = useInstallFromMarketplaceQueryHook(options)
  const isOpen = isShowInstallFromMarketplace && Boolean(marketplaceInstall || bundleInfo)
  const [retainedTarget, setRetainedTarget] = useState(() =>
    isOpen ? { marketplaceInstall, bundleInfo, dependencies } : null,
  )

  if (
    isOpen &&
    (marketplaceInstall?.uniqueIdentifier !==
      retainedTarget?.marketplaceInstall?.uniqueIdentifier ||
      bundleInfo !== retainedTarget?.bundleInfo ||
      dependencies !== retainedTarget?.dependencies)
  ) {
    setRetainedTarget({ marketplaceInstall, bundleInfo, dependencies })
  }

  if (!retainedTarget) return null

  return (
    <InstallFromMarketplace
      open={isOpen}
      manifest={retainedTarget.marketplaceInstall?.manifest as PluginManifestInMarket}
      uniqueIdentifier={retainedTarget.marketplaceInstall?.uniqueIdentifier ?? ''}
      isBundle={!!retainedTarget.bundleInfo}
      dependencies={retainedTarget.dependencies}
      installContextCategory={installContextCategory}
      onClose={hideInstallFromMarketplace}
      onSuccess={hideInstallFromMarketplace}
    />
  )
}

export default InstallFromMarketplaceQuery
