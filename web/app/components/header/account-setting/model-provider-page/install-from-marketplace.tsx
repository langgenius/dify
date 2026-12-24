import type { Plugin } from '@/app/components/plugins/types'
import type { MarketplaceLinks } from '@/features/marketplace/links'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Separator } from '@langgenius/dify-ui/separator'
import { useQuery } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import List from '@/app/components/plugins/marketplace/list'
import { usePluginSettingsAccess } from '@/app/components/plugins/plugin-page/use-reference-setting'
import ProviderCard, { ProviderCardListSkeleton } from '@/app/components/plugins/provider-card'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { useResolvedTheme } from '@/features/theme/hooks'
import { consoleQuery } from '@/service/console'
import { useMarketplaceAllPlugins } from './hooks'

const CARD_CLASS_NAME = 'h-36.5'
const CARD_CONTAINER_CLASS_NAME = 'grid grid-cols-3 gap-2'

type InstallFromMarketplaceProps = {
  marketplace: MarketplaceLinks
  searchText: string
  stepByStepTourTarget?: string
}
const InstallFromMarketplace = ({
  marketplace,
  searchText,
  stepByStepTourTarget,
}: InstallFromMarketplaceProps) => {
  const { t } = useTranslation(['plugin', 'modelProvider', 'common'])
  const theme = useResolvedTheme()
  const { canInstallPlugin } = usePluginSettingsAccess()
  const [collapse, setCollapse] = useState(false)
  const [hasEnteredViewport, setHasEnteredViewport] = useState(
    () => !globalThis.IntersectionObserver,
  )
  const [hasBeenReopened, setHasBeenReopened] = useState(false)
  const sectionRef = useRef<HTMLDivElement>(null)
  const shouldLoadMarketplace = !collapse && (hasEnteredViewport || !!searchText || hasBeenReopened)
  const {
    data: installedPluginIds,
    isLoading: isLoadingInstalledPluginIds,
    isLoadingError: hasInstalledPluginIdsError,
    refetch: refetchInstalledPluginIds,
  } = useQuery({
    ...consoleQuery.workspaces.current.plugin.installedIds.get.queryOptions({
      input: { query: { category: 'model' } },
      enabled: shouldLoadMarketplace,
    }),
    select: (data) => data.plugin_ids,
  })
  const hasLoadedInstalledPluginIds = installedPluginIds !== undefined
  const { plugins: allPlugins, isLoading: isAllPluginsLoading } = useMarketplaceAllPlugins(
    searchText,
    installedPluginIds ?? [],
    shouldLoadMarketplace && hasLoadedInstalledPluginIds,
  )

  useEffect(() => {
    const section = sectionRef.current
    if (!section || hasEnteredViewport) return

    const observer = new IntersectionObserver(([entry]) => {
      if (!entry?.isIntersecting) return
      setHasEnteredViewport(true)
      observer.disconnect()
    })
    observer.observe(section)
    return () => observer.disconnect()
  }, [hasEnteredViewport])

  const handleToggle = () => {
    setCollapse((previous) => {
      if (previous) setHasBeenReopened(true)
      return !previous
    })
  }

  const cardRender = useCallback(
    (plugin: Plugin) => {
      if (plugin.type === 'bundle') return null

      return (
        <ProviderCard
          key={plugin.plugin_id}
          className={CARD_CLASS_NAME}
          marketplace={marketplace}
          payload={plugin}
        />
      )
    },
    [marketplace],
  )

  return (
    <div
      ref={sectionRef}
      id="model-provider-marketplace"
      className="flex scroll-mt-4 flex-col gap-2"
    >
      <Separator className="my-2" />
      <div className="relative flex flex-col gap-2">
        <div
          aria-hidden
          className="pointer-events-none absolute inset-x-0 top-0 h-43.5"
          data-step-by-step-tour-target={stepByStepTourTarget}
        />
        <div className="flex h-5 items-center justify-between">
          <button
            type="button"
            className="flex items-center gap-1 border-0 bg-transparent p-0 text-start system-md-semibold text-text-primary"
            onClick={handleToggle}
            aria-expanded={!collapse}
          >
            <span
              className={cn(
                'i-ri-arrow-down-s-line size-4',
                collapse && '-rotate-90 rtl:rotate-90',
              )}
            />
            {t(($) => $['modelProvider.installProvider'], { ns: 'modelProvider' })}
          </button>
          <div className="flex items-center gap-1">
            <span className="system-sm-regular text-text-tertiary">
              {t(($) => $['modelProvider.discoverMore'], { ns: 'modelProvider' })}
            </span>
            <TextLink
              target="_blank"
              href={marketplace.category(PluginCategoryEnum.model, { theme })}
              className="system-sm-medium"
            >
              {t(($) => $['marketplace.difyMarketplace'], { ns: 'plugin' })}
            </TextLink>
          </div>
        </div>
        {!collapse && (isLoadingInstalledPluginIds || isAllPluginsLoading) && (
          <ProviderCardListSkeleton
            cardClassName={CARD_CLASS_NAME}
            cardContainerClassName={CARD_CONTAINER_CLASS_NAME}
          />
        )}
        {!collapse && hasInstalledPluginIdsError && (
          <div className="flex flex-col items-center gap-2 py-4">
            <span className="system-sm-regular text-text-tertiary" role="alert">
              {t(($) => $['errorBoundary.title'], { ns: 'common' })}
            </span>
            <Button
              onClick={() => {
                void refetchInstalledPluginIds()
              }}
            >
              {t(($) => $['operation.retry'], { ns: 'common' })}
            </Button>
          </div>
        )}
        {!isAllPluginsLoading && !collapse && hasLoadedInstalledPluginIds && (
          <List
            marketplaceCollections={[]}
            marketplaceCollectionPluginsMap={{}}
            plugins={allPlugins}
            showInstallButton={canInstallPlugin}
            cardContainerClassName={CARD_CONTAINER_CLASS_NAME}
            cardRender={cardRender}
            emptyClassName="h-auto"
          />
        )}
      </div>
    </div>
  )
}

export default InstallFromMarketplace
