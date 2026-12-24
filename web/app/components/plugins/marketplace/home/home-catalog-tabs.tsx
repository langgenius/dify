import { cn } from '@langgenius/dify-ui/cn'
import { Link } from 'react-router'
import { useTranslation } from '#i18n'

export type HomeCatalogTab = 'plugins' | 'templates'
export type HomeCatalogTabLabels = Record<HomeCatalogTab, string>

type HomeCatalogTabsProps = {
  activeTab?: HomeCatalogTab | null
  className?: string
  isMarketplacePlatform: boolean
  labels?: HomeCatalogTabLabels
  language?: string
}

const HomeCatalogTabs = ({
  activeTab = 'plugins',
  className,
  isMarketplacePlatform,
  labels,
  language,
}: HomeCatalogTabsProps) => {
  const { t } = useTranslation(['navigation'])
  const { t: tPlugin } = useTranslation(['plugin'])
  const catalogParams = language ? { language } : undefined
  const getRelativeCatalogHref = (path: string) => {
    const searchParams = new URLSearchParams(catalogParams)
    const queryString = searchParams.toString()
    return queryString ? `${path}?${queryString}` : path
  }
  const pluginsHref = isMarketplacePlatform
    ? getRelativeCatalogHref('/plugins')
    : getRelativeCatalogHref('/marketplace')
  const templatesHref = getRelativeCatalogHref('/templates')
  const isPluginsActive = activeTab === 'plugins'
  const isTemplatesActive = activeTab === 'templates'
  const pluginsLabel =
    labels?.plugins ?? tPlugin(($) => $['marketplace.home.plugins'], { ns: 'plugin' })
  const templatesLabel =
    labels?.templates ?? tPlugin(($) => $['marketplace.home.templates'], { ns: 'plugin' })

  return (
    <nav
      aria-label={t(($) => $['mainNav.marketplace'], { ns: 'navigation' })}
      className={cn('flex h-8 items-center gap-1', className)}
    >
      <Link
        to={pluginsHref}
        aria-label={pluginsLabel}
        aria-current={isPluginsActive ? 'page' : undefined}
        className={cn(
          'flex h-8 items-start rounded-lg px-[9px] pt-2 outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          isPluginsActive ? 'body-sm-medium' : 'body-sm-regular',
          isPluginsActive
            ? 'bg-state-base-active text-text-primary'
            : 'text-text-tertiary hover:bg-state-base-hover',
        )}
      >
        {pluginsLabel}
      </Link>
      <Link
        to={templatesHref}
        aria-label={templatesLabel}
        aria-current={isTemplatesActive ? 'page' : undefined}
        className={cn(
          'relative flex h-8 items-center rounded-[10px] p-2 outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          isTemplatesActive ? 'body-sm-medium' : 'body-sm-regular',
          isTemplatesActive
            ? 'bg-state-base-active text-text-primary'
            : 'text-text-tertiary hover:bg-state-base-hover',
        )}
      >
        {templatesLabel}
      </Link>
    </nav>
  )
}

export default HomeCatalogTabs
