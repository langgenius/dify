import type { MarketplaceTemplate } from '@dify/contracts/marketplace'
import type { TemplateCategory } from './categories'
import type { Locale } from '@/i18n/locale'
import { cn } from '@langgenius/dify-ui/cn'
import { queryOptions, useSuspenseQuery } from '@tanstack/react-query'
import { Navigate } from 'react-router'
import { useTranslation } from '#i18n'
import {
  getMarketplaceTemplateCollectionsAndTemplates,
  searchMarketplaceTemplates,
  TEMPLATE_SEARCH_PAGE_SIZE,
} from '@/service/marketplace-template-discovery'
import { fetchPluginBanners } from '../home/banners'
import CatalogLanguagesFilter from '../home/catalog-languages-filter'
import HomeCatalogNavigation from '../home/home-catalog-navigation'
import HomeCatalogTabs from '../home/home-catalog-tabs'
import HomeHeader from '../home/home-header'
import HomeHero from '../home/home-hero'
import HomeSearch from '../home/home-search'
import { HomeShell } from '../home/home-shell'
import styles from '../home/home-sticky.module.css'
import { GRID_CLASS } from '../list/collection-constants'
import TemplateCard from './template-card'
import TemplateCategoryNavigation from './template-category-navigation'
import TemplateCollectionList from './template-collection-list'
import {
  filterTemplatesForLocale,
  parseListParam,
  resolveTemplateSearchLanguages,
} from './template-language'
import { buildTemplatesHref, PAGE_LINK_CLASS } from './template-links'
import TemplatePagination from './template-pagination'

type EmbeddedTemplatesMarketplaceProps = {
  category: TemplateCategory
  languages?: string | string[]
  locale: Locale
  page?: number
  query: string
  sortBy?: string
  sortOrder?: string
  view?: string
}

function EmptyState({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-60 items-center justify-center rounded-xl border border-dashed border-divider-regular text-sm text-text-tertiary">
      {children}
    </div>
  )
}

function TemplateGrid({
  partnerText,
  templates,
}: {
  partnerText: string
  templates: MarketplaceTemplate[]
}) {
  return (
    <div className={GRID_CLASS}>
      {templates.map((template) => (
        <TemplateCard key={template.id} partnerText={partnerText} template={template} />
      ))}
    </div>
  )
}

// The retry link is a plain anchor on purpose: a full navigation loads everything again.
function LoadErrorState({
  message,
  retryHref,
  retryLabel,
}: {
  message: string
  retryHref: string
  retryLabel: string
}) {
  return (
    <div className="flex min-h-60 flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-divider-regular text-sm text-text-tertiary">
      <span>{message}</span>
      <a href={retryHref} className={PAGE_LINK_CLASS}>
        {retryLabel}
      </a>
    </div>
  )
}

const CATALOG_STALE_TIME = 5 * 60 * 1000

function templatesCatalogQueryOptions({
  category,
  locale,
  normalizedQuery,
  page,
  searchLanguages,
  showCollections,
  sortBy,
  sortOrder,
}: {
  category: TemplateCategory
  locale: Locale
  normalizedQuery: string
  page: number
  searchLanguages: string[]
  showCollections: boolean
  sortBy?: string
  sortOrder?: string
}) {
  return queryOptions({
    queryKey: [
      'marketplace-templates-catalog',
      showCollections,
      category,
      page,
      normalizedQuery,
      sortBy ?? '',
      sortOrder ?? '',
      searchLanguages.join(','),
      locale,
    ],
    queryFn: async () => {
      const [collectionsResult, searchResult, banners] = await Promise.all([
        showCollections ? getMarketplaceTemplateCollectionsAndTemplates() : Promise.resolve(null),
        showCollections
          ? Promise.resolve(null)
          : searchMarketplaceTemplates({
              category,
              page,
              query: normalizedQuery,
              sortBy,
              sortOrder,
              languages: searchLanguages,
            }),
        fetchPluginBanners(locale, 'templates').catch(() => []),
      ])
      return { collectionsResult, searchResult, banners }
    },
    // The service reports failures as results, which must not be reused like a loaded catalog.
    staleTime: ({ state: { data } }) =>
      data?.collectionsResult?.ok === false || data?.searchResult?.ok === false
        ? 0
        : CATALOG_STALE_TIME,
  })
}

export function EmbeddedTemplatesMarketplace({
  category,
  languages,
  locale,
  page = 1,
  query,
  sortBy,
  sortOrder,
  view,
}: EmbeddedTemplatesMarketplaceProps) {
  const normalizedQuery = query.trim()
  const selectedLanguages = parseListParam(languages)
  const searchLanguages = resolveTemplateSearchLanguages(selectedLanguages, locale)
  const showCollections =
    category === 'all' && !normalizedQuery && view !== 'search' && selectedLanguages.length === 0

  const { t } = useTranslation(['plugin', 'app', 'explore', 'pluginTags', 'common'])

  const { data: catalogData } = useSuspenseQuery(
    templatesCatalogQueryOptions({
      category,
      locale,
      normalizedQuery,
      page,
      searchLanguages,
      showCollections,
      sortBy,
      sortOrder,
    }),
  )

  const { collectionsResult, searchResult, banners } = catalogData

  const categoryLabels = {
    all: t(($) => $['category.all'], { ns: 'plugin' }),
    marketing: t(($) => $['marketplace.template.category.marketing'], { ns: 'app' }),
    sales: t(($) => $['marketplace.template.category.sales'], { ns: 'app' }),
    support: t(($) => $['marketplace.template.category.support'], { ns: 'app' }),
    operations: t(($) => $['marketplace.template.category.operations'], { ns: 'app' }),
    it: t(($) => $['marketplace.template.category.it'], { ns: 'app' }),
    knowledge: t(($) => $['marketplace.template.category.knowledge'], { ns: 'app' }),
    design: t(($) => $['marketplace.template.category.design'], { ns: 'app' }),
    others: t(($) => $['tags.other'], { ns: 'pluginTags' }),
  }
  const pageCount = Math.ceil((searchResult?.total ?? 0) / TEMPLATE_SEARCH_PAGE_SIZE)
  if (searchResult?.ok && searchResult.total > 0 && page > pageCount) {
    return (
      <Navigate
        to={buildTemplatesHref({
          category,
          languages: selectedLanguages,
          page: pageCount,
          query: normalizedQuery,
          sortBy,
          sortOrder,
          view,
        })}
        replace
      />
    )
  }

  const templates = searchResult?.templates ?? []
  const visibleTemplatesByCollection = Object.fromEntries(
    (collectionsResult?.collections ?? []).map((collection) => [
      collection.name,
      filterTemplatesForLocale(
        collectionsResult?.templatesByCollection[collection.name] ?? [],
        locale,
      ),
    ]),
  )
  const hasVisibleCollections = (collectionsResult?.collections ?? []).some(
    (collection) => (visibleTemplatesByCollection[collection.name]?.length ?? 0) > 0,
  )
  const pluginsLabel = t(($) => $['marketplace.home.plugins'], { ns: 'plugin' })
  const templatesLabel = t(($) => $['marketplace.home.templates'], { ns: 'plugin' })
  const partnerText = t(($) => $['marketplace.partnerTip'], { ns: 'plugin' })
  const loadFailed = collectionsResult
    ? !collectionsResult.ok
    : searchResult
      ? !searchResult.ok
      : false
  const currentHref = buildTemplatesHref({
    category,
    languages: selectedLanguages,
    page,
    query: normalizedQuery,
    sortBy,
    sortOrder,
    view,
  })
  const loadErrorState = (
    <LoadErrorState
      message={t(($) => $['marketplace.loadError'], { ns: 'plugin' })}
      retryHref={currentHref}
      retryLabel={t(($) => $['operation.retry'], { ns: 'common' })}
    />
  )

  return (
    <HomeShell
      banners={banners}
      isMarketplacePlatform={false}
      page="templates"
      header={
        <HomeHeader
          activeTab="templates"
          catalogLabels={{ plugins: pluginsLabel, templates: templatesLabel }}
          isMarketplacePlatform={false}
        />
      }
      hero={
        <HomeHero
          isMarketplacePlatform={false}
          title={templatesLabel}
          subtitle={t(($) => $['apps.description'], { ns: 'explore' })}
        />
      }
      search={<HomeSearch enableSearchShortcut={false} />}
      navigation={
        <HomeCatalogNavigation
          isMarketplacePlatform={false}
          catalogTabs={
            <HomeCatalogTabs
              activeTab="templates"
              isMarketplacePlatform={false}
              labels={{ plugins: pluginsLabel, templates: templatesLabel }}
            />
          }
          catalogCategories={
            <TemplateCategoryNavigation
              activeCategory={category}
              ariaLabel={t(($) => $.allCategories, { ns: 'plugin' })}
              labels={categoryLabels}
              languages={selectedLanguages}
              query={query}
            />
          }
          catalogTrailing={<CatalogLanguagesFilter />}
        />
      }
    >
      <div
        className={cn(
          'relative flex grow flex-col bg-background-default px-8 py-2',
          styles.catalogContent,
        )}
      >
        {loadFailed ? (
          loadErrorState
        ) : collectionsResult ? (
          hasVisibleCollections ? (
            <TemplateCollectionList
              becomePartnerText={t(($) => $['marketplace.becomePartner'], {
                ns: 'plugin',
              })}
              collections={collectionsResult.collections}
              locale={locale}
              partnerText={partnerText}
              templatesByCollection={visibleTemplatesByCollection}
              viewMoreText={t(($) => $['marketplace.viewMore'], { ns: 'plugin' })}
            />
          ) : (
            <EmptyState>{t(($) => $['newApp.noTemplateFound'], { ns: 'app' })}</EmptyState>
          )
        ) : (
          <>
            <div className="mb-5 text-end text-sm text-text-tertiary">
              {t(($) => $['apps.resultNum'], { ns: 'explore', num: templates.length })}
            </div>
            {templates.length > 0 ? (
              <TemplateGrid partnerText={partnerText} templates={templates} />
            ) : (
              <EmptyState>{t(($) => $['newApp.noTemplateFound'], { ns: 'app' })}</EmptyState>
            )}
            <TemplatePagination
              category={category}
              languages={selectedLanguages}
              navigationLabel={t(($) => $['pagination.pageNumber'], { ns: 'common' })}
              nextLabel={t(($) => $['pagination.next'], { ns: 'common' })}
              page={page}
              pageCount={pageCount}
              previousLabel={t(($) => $['pagination.previous'], { ns: 'common' })}
              query={normalizedQuery}
              sortBy={sortBy}
              sortOrder={sortOrder}
              view={view}
            />
          </>
        )}
      </div>
    </HomeShell>
  )
}
