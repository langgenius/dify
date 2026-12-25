import type { Plugin, PluginCategoryEnum } from '@/app/components/plugins/types'
import type { MarketplaceLinks } from '@/features/marketplace/links'
import { cn } from '@langgenius/dify-ui/cn'
import { useEffect, useImperativeHandle, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { TextLink } from '@/app/components/base/text-link'
import useStickyScroll, { ScrollPosition } from '../use-sticky-scroll'
import Item from './item'

export type ListProps = {
  marketplace: MarketplaceLinks
  wrapElemRef: React.RefObject<HTMLElement | null>
  list: Plugin[]
  searchText: string
  tags: string[]
  category?: PluginCategoryEnum
  toolContentClassName?: string
  disableMaxWidth?: boolean
  hideFindMoreFooter?: boolean
  ref?: React.Ref<ListRef>
}

export type ListRef = { handleScroll: () => void }

function List({
  marketplace,
  wrapElemRef,
  searchText,
  tags,
  list,
  category,
  toolContentClassName,
  disableMaxWidth = false,
  hideFindMoreFooter = false,
  ref,
}: ListProps) {
  const { t } = useTranslation(['plugin'])
  const noFilter = !searchText && tags.length === 0
  const hasRes = list.length > 0
  const urlWithSearchText = marketplace.category(category, {
    q: searchText,
    tags: tags.join(','),
  })
  const nextToStickyELemRef = useRef<HTMLDivElement>(null)

  const { handleScroll, scrollPosition } = useStickyScroll({
    wrapElemRef,
    nextToStickyELemRef,
  })

  useImperativeHandle(ref, () => ({
    handleScroll,
  }))

  const measuredListRef = useRef<typeof list | null>(null)
  useEffect(() => {
    if (measuredListRef.current === list) return
    measuredListRef.current = list
    handleScroll()
  }, [handleScroll, list])

  const handleScrollToResults = () => {
    nextToStickyELemRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  if (noFilter) {
    if (hideFindMoreFooter) return null

    return (
      <footer className="sticky bottom-0 z-10 flex h-8 items-center border-t border-divider-subtle bg-components-panel-bg-blur px-4 py-1 system-sm-medium">
        <Link
          className="inline-flex items-center rounded-md text-text-tertiary hover:text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
          to={marketplace.category(category)}
          target="_blank"
          rel="noopener noreferrer"
        >
          <span>{t(($) => $.findMoreInMarketplace, { ns: 'plugin' })}</span>
          <span aria-hidden className="ms-0.5 i-ri-arrow-right-up-line size-3" />
        </Link>
      </footer>
    )
  }

  const maxWidthClassName = toolContentClassName || 'max-w-full'

  return (
    <>
      {hasRes && (
        <div
          className={cn(
            'sticky z-10 flex h-8 justify-between px-4 py-1 system-sm-medium text-text-primary',
            scrollPosition === ScrollPosition.aboveTheWrap &&
              'top-0 h-9 bg-components-panel-bg-blur pt-3 pb-2 shadow-xs',
            scrollPosition === ScrollPosition.showing && 'bottom-0 pt-3 pb-1',
            scrollPosition === ScrollPosition.belowTheWrap &&
              'bottom-0 items-center border-t border-divider-subtle bg-components-panel-bg-blur',
            !disableMaxWidth && maxWidthClassName,
          )}
        >
          {scrollPosition === ScrollPosition.belowTheWrap ? (
            <button
              type="button"
              className="flex min-w-0 flex-1 items-center rounded-md border-0 bg-transparent p-0 text-start focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
              onClick={handleScrollToResults}
            >
              {t(($) => $.fromMarketplace, { ns: 'plugin' })}
            </button>
          ) : (
            <Link
              to={urlWithSearchText}
              target="_blank"
              rel="noopener noreferrer"
              className="flex min-w-0 flex-1 items-center rounded-md focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
            >
              {t(($) => $.fromMarketplace, { ns: 'plugin' })}
            </Link>
          )}
          <TextLink href={urlWithSearchText} target="_blank" className="ms-2 shrink-0 self-center">
            {t(($) => $.searchInMarketplace, { ns: 'plugin' })}
          </TextLink>
        </div>
      )}
      <div className={cn('p-1', !disableMaxWidth && maxWidthClassName)} ref={nextToStickyELemRef}>
        {list.map((item) => (
          <Item key={item.plugin_id} marketplace={marketplace} payload={item} />
        ))}
      </div>
    </>
  )
}

export default List
