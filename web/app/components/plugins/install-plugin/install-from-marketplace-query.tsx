import type { PluginCategoryEnum, PluginManifestInMarket } from '../types'
import { Button } from '@langgenius/dify-ui/button'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useInstallFromMarketplaceQuery } from './hooks/use-install-from-marketplace-query'
import InstallFromMarketplace from './install-from-marketplace'

type InstallFromMarketplaceQueryProps = {
  installContextCategory?: PluginCategoryEnum
}

const InstallFromMarketplaceQuery = ({
  installContextCategory,
}: InstallFromMarketplaceQueryProps) => {
  const { t } = useTranslation(['common'])
  const {
    accessFailed,
    bundleInfo,
    dependencies,
    hideInstallFromMarketplace,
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
    return (
      <div className="flex shrink-0 flex-col items-center gap-2 py-4">
        <span className="system-sm-regular text-text-tertiary" role="alert">
          {t(($) => $['errorBoundary.title'], { ns: 'common' })}
        </span>
        <Button onClick={retryAccess}>{t(($) => $['operation.retry'], { ns: 'common' })}</Button>
      </div>
    )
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
