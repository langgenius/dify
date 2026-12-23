'use client'

import type { MarketplaceCollection, SearchParamsFromCollection } from '@dify/contracts/marketplace'
import type { Plugin } from '@/app/components/plugins/types'
import { cn } from '@langgenius/dify-ui/cn'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useEffect, useId, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { useLocale, useTranslation } from '#i18n'
import { TextLink } from '@/app/components/base/text-link'
import { MarketplaceCardSkeleton } from '@/app/components/plugins/card'
import { getPluginLanguage } from '@/i18n/metadata'
import { trackMarketplaceSiteEvent } from '@/utils/marketplace-site-track'
import { useMarketplaceMoreClick } from '../atoms'
import { MARKETPLACE_CONTAINER_ID } from '../constants'
import { buildCarouselPages } from '../utils'
import CardWrapper from './card-wrapper'
import Carousel from './carousel'
import { BECOME_PARTNER_URL, GRID_CLASS, PARTNER_COLLECTION_NAMES } from './collection-constants'
import styles from './partner-header.module.css'
import { useCarouselItemsPerPage } from './use-carousel-items-per-page'

const COLLECTION_PRELOAD_MARGIN = '320px 0px'
const COLLECTION_INTERSECTION_THRESHOLD = 0.01
const MAX_PLACEHOLDER_CARDS = 8

type ListWithCollectionProps = {
  marketplaceCollections: MarketplaceCollection[]
  marketplaceCollectionPluginsMap: Record<string, Plugin[]>
  showInstallButton?: boolean
  linkToMarketplaceDetail?: boolean
  cardContainerClassName?: string
  cardRender?: (plugin: Plugin) => React.JSX.Element | null
  onCollectionMoreClick?: (searchParams?: SearchParamsFromCollection) => void
  installedPluginIds?: ReadonlySet<string>
  deferOffscreenCollections?: boolean
}

type PluginCardProps = {
  plugin: Plugin
  showInstallButton?: boolean
  cardRender?: (plugin: Plugin) => React.JSX.Element | null
  isInstalled?: boolean
  linkToMarketplaceDetail?: boolean
  section?: string
}

const PluginCard = ({
  plugin,
  showInstallButton,
  cardRender,
  isInstalled,
  linkToMarketplaceDetail,
  section,
}: PluginCardProps) => {
  if (cardRender) return cardRender(plugin)

  return (
    <CardWrapper
      plugin={plugin}
      showInstallButton={showInstallButton}
      isInstalled={isInstalled}
      linkToMarketplaceDetail={linkToMarketplaceDetail}
      section={section}
    />
  )
}

type CollectionSectionProps = {
  collection: MarketplaceCollection
  plugins: Plugin[]
  itemsPerPage: number
  showInstallButton?: boolean
  linkToMarketplaceDetail?: boolean
  cardContainerClassName?: string
  cardRender?: (plugin: Plugin) => React.JSX.Element | null
  onMoreClick: (searchParams?: SearchParamsFromCollection) => void
  installedPluginIds?: ReadonlySet<string>
  deferMount: boolean
}

const CollectionPlaceholder = ({
  cardContainerClassName,
  count,
}: {
  cardContainerClassName?: string
  count: number
}) => (
  <div
    aria-hidden
    className={cn('mt-2', GRID_CLASS, cardContainerClassName)}
    data-marketplace-collection-placeholder
  >
    {Array.from({ length: count }, (_, index) => (
      <div
        key={index}
        className="h-[148px] min-w-0 rounded-xl border border-components-panel-border-subtle bg-background-default-subtle"
      />
    ))}
  </div>
)

const emptySubscribe = () => () => {}
const getMissingObserverSnapshot = () => typeof IntersectionObserver === 'undefined'
const getServerMissingObserverSnapshot = () => false

const CollectionSection = ({
  collection,
  plugins,
  itemsPerPage,
  showInstallButton,
  linkToMarketplaceDetail,
  cardContainerClassName,
  cardRender,
  onMoreClick,
  installedPluginIds,
  deferMount,
}: CollectionSectionProps) => {
  const { t } = useTranslation(['plugin'])
  const locale = useLocale()
  const collectionLabelId = useId()
  const sectionRef = useRef<HTMLDivElement>(null)
  const [intersected, setIntersected] = useState(false)
  const isMissingObserver = useSyncExternalStore(
    emptySubscribe,
    getMissingObserverSnapshot,
    getServerMissingObserverSnapshot,
  )
  const isMounted = !deferMount || isMissingObserver || intersected
  const pages = useMemo(() => buildCarouselPages(plugins, itemsPerPage), [itemsPerPage, plugins])
  const hasMultiplePages = pages.length > 1
  const isPartnersCollection = PARTNER_COLLECTION_NAMES.has(collection.name)

  useEffect(() => {
    if (isMounted || typeof IntersectionObserver === 'undefined') return

    const section = sectionRef.current
    if (!section) return

    const observer = new IntersectionObserver(
      ([entry]) => {
        if (!entry?.isIntersecting) return

        setIntersected(true)
        observer.disconnect()
      },
      {
        root: document.getElementById(MARKETPLACE_CONTAINER_ID),
        rootMargin: COLLECTION_PRELOAD_MARGIN,
        threshold: COLLECTION_INTERSECTION_THRESHOLD,
      },
    )

    observer.observe(section)

    return () => observer.disconnect()
  }, [isMounted])

  const carouselPages = useMemo(
    () =>
      pages.map((pageItems, pageIndex) => ({
        id: `${collection.name}-${itemsPerPage}-${pageIndex}`,
        content: (
          <div className={cn(GRID_CLASS, cardContainerClassName)}>
            {pageItems.map((plugin) => (
              <div key={plugin.plugin_id} className="min-w-0 *:w-full">
                <PluginCard
                  plugin={plugin}
                  showInstallButton={showInstallButton}
                  linkToMarketplaceDetail={linkToMarketplaceDetail}
                  cardRender={cardRender}
                  isInstalled={installedPluginIds?.has(plugin.plugin_id)}
                  section={collection.name}
                />
              </div>
            ))}
          </div>
        ),
      })),
    [
      cardContainerClassName,
      cardRender,
      collection.name,
      installedPluginIds,
      itemsPerPage,
      linkToMarketplaceDetail,
      pages,
      showInstallButton,
    ],
  )

  return (
    <div ref={sectionRef} className="py-3" data-marketplace-collection={collection.name}>
      <div className="flex items-end justify-between">
        <div
          className={cn(
            isPartnersCollection && styles.partnerHeader,
            isPartnersCollection && hasMultiplePages && styles.partnerHeaderWithNavigation,
          )}
        >
          <div
            id={collectionLabelId}
            className={cn(
              'title-xl-semi-bold text-text-primary',
              isPartnersCollection && styles.partnerTitle,
            )}
          >
            {collection.label[getPluginLanguage(locale)]}
          </div>
          <div
            className={cn(
              'flex items-center gap-x-2 system-xs-regular text-text-tertiary',
              isPartnersCollection && styles.partnerMetadata,
            )}
          >
            {isPartnersCollection ? (
              <span className={styles.partnerDescription}>
                {collection.description[getPluginLanguage(locale)]}
              </span>
            ) : (
              collection.description[getPluginLanguage(locale)]
            )}
            {isPartnersCollection && (
              <>
                <span className={cn(styles.partnerSeparator, 'text-divider-regular')}>|</span>
                <TextLink
                  href={BECOME_PARTNER_URL}
                  target="_blank"
                  className={cn(styles.partnerAction, 'flex items-center')}
                  onClick={() => {
                    trackMarketplaceSiteEvent('marketplace_creator_partner_click', {
                      click_target: 'Become a Partner',
                    })
                  }}
                >
                  <span className={styles.partnerActionLabel}>
                    {t(($) => $['marketplace.becomePartner'], { ns: 'plugin' })}
                  </span>
                </TextLink>
              </>
            )}
          </div>
        </div>
        {collection.searchable && !hasMultiplePages && (
          <button
            type="button"
            className="flex items-center system-xs-medium text-text-accent"
            onClick={() => onMoreClick(collection.search_params)}
          >
            {t(($) => $['marketplace.viewMore'], { ns: 'plugin' })}
            <span aria-hidden className="i-ri-arrow-right-s-line size-4" />
          </button>
        )}
      </div>
      {!isMounted ? (
        <CollectionPlaceholder
          cardContainerClassName={cardContainerClassName}
          count={Math.min(plugins.length, itemsPerPage, MAX_PLACEHOLDER_CARDS)}
        />
      ) : hasMultiplePages ? (
        <Carousel
          pages={carouselPages}
          aria-labelledby={collectionLabelId}
          className="mt-2"
          showNavigation
          showPagination
          autoPlay={isPartnersCollection}
          autoPlayInterval={5000}
          deferMountPages={deferMount}
          pauseWhenOffscreen={deferMount}
        />
      ) : (
        <div className={cn('mt-2', GRID_CLASS, cardContainerClassName)}>
          {plugins.map((plugin) => (
            <PluginCard
              key={plugin.plugin_id}
              plugin={plugin}
              showInstallButton={showInstallButton}
              linkToMarketplaceDetail={linkToMarketplaceDetail}
              cardRender={cardRender}
              isInstalled={installedPluginIds?.has(plugin.plugin_id)}
              section={collection.name}
            />
          ))}
        </div>
      )}
    </div>
  )
}

const ListWithCollection = ({
  marketplaceCollections,
  marketplaceCollectionPluginsMap,
  showInstallButton,
  linkToMarketplaceDetail,
  cardContainerClassName,
  cardRender,
  onCollectionMoreClick,
  installedPluginIds,
  deferOffscreenCollections = false,
}: ListWithCollectionProps) => {
  const defaultOnMoreClick = useMarketplaceMoreClick()
  const handleMoreClick = onCollectionMoreClick ?? defaultOnMoreClick
  const itemsPerPage = useCarouselItemsPerPage()

  return marketplaceCollections
    .filter((collection) => marketplaceCollectionPluginsMap[collection.name]?.length)
    .map((collection, index) => (
      <CollectionSection
        key={collection.name}
        collection={collection}
        plugins={marketplaceCollectionPluginsMap[collection.name]!}
        itemsPerPage={itemsPerPage}
        showInstallButton={showInstallButton}
        linkToMarketplaceDetail={linkToMarketplaceDetail}
        cardContainerClassName={cardContainerClassName}
        cardRender={cardRender}
        onMoreClick={handleMoreClick}
        installedPluginIds={installedPluginIds}
        // The first collection is above-the-fold content: it must render its
        // cards in the server-rendered HTML so a direct visit shows real
        // content without waiting for client-side JS. Only collections below
        // it defer to the IntersectionObserver.
        deferMount={deferOffscreenCollections && index > 0}
      />
    ))
}

type CollectionSkeletonProps = {
  cardContainerClassName?: string
  /** Search results have no title. */
  showTitle: boolean
}

/** Stands in for the first page of a collection, or of the search results. */
export function CollectionSkeleton({ cardContainerClassName, showTitle }: CollectionSkeletonProps) {
  const itemsPerPage = useCarouselItemsPerPage()

  return (
    <div className={cn(showTitle && 'py-3')}>
      {showTitle && <SkeletonText className="w-24 title-xl-semi-bold" />}
      <div className={cn(showTitle && 'mt-2', GRID_CLASS, cardContainerClassName)}>
        {Array.from({ length: itemsPerPage }, (_, index) => (
          <MarketplaceCardSkeleton key={index} />
        ))}
      </div>
    </div>
  )
}

export default ListWithCollection
