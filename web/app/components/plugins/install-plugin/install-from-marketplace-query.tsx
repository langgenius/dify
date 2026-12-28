import type { PluginCategoryEnum, PluginManifestInMarket } from '../types'
import { useState } from 'react'
import { LoadError } from '@/app/components/base/load-error'
import { useInstallFromMarketplaceQuery } from './hooks/use-install-from-marketplace-query'
import InstallFromMarketplace from './install-from-marketplace'

type InstallFromMarketplaceQueryProps = {
  installContextCategory?: PluginCategoryEnum
}

const InstallFromMarketplaceQuery = ({
  installContextCategory,
}: InstallFromMarketplaceQueryProps) => {
  const {
    accessFailed,
    bundleInfo,
    dependencies,
    hideInstallFromMarketplace,
    isRetryingAccess,
    isShowInstallFromMarketplace,
    marketplaceInstall,
    retryAccess,
  } = useInstallFromMarketplaceQuery()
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

  if (accessFailed) {
    return <LoadError className="shrink-0" isRetrying={isRetryingAccess} onRetry={retryAccess} />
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
