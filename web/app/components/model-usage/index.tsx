'use client'

import type { SelectedModel } from './types'
import type { AppListUrlQuery } from '@/app/components/apps/query-params'
import { useQuery } from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AppPublishFilter } from '@/app/components/apps/app-publish-filter'
import { supportsPublishStatusFilter } from '@/app/components/apps/app-type'
import { AppTypeFilter } from '@/app/components/apps/app-type-filter'
import { useStudioListHref } from '@/app/components/apps/list-navigation-state'
import { SearchInput } from '@/app/components/base/search-input'
import Link from '@/next/link'
import { consoleQuery } from '@/service/console'
import { ModelList } from './model-list'
import { ReferencePanel } from './reference-panel'

const REFERENCE_PAGE_SIZE = 20
const SEARCH_DEBOUNCE_MS = 250

type AppCategory = AppListUrlQuery['category']
type PublishStatus = AppListUrlQuery['published']

export default function ModelUsagePage() {
  const { t } = useTranslation(['modelUsage'])
  const appsHref = useStudioListHref('/apps')
  const [searchText, setSearchText] = useState('')
  const keyword = useDebouncedValue(searchText.trim(), SEARCH_DEBOUNCE_MS)
  const [appType, setAppType] = useState<AppCategory>('all')
  const [scope, setScope] = useState<PublishStatus>('all')
  const [selected, setSelected] = useState<SelectedModel | null>(null)
  const [referencePage, setReferencePage] = useState(1)

  // The type filter's "all" is the absence of a filter, not an app mode.
  const appModeFilter = appType === 'all' ? undefined : appType

  const modelsQuery = useQuery(
    consoleQuery.workspaces.current.modelUsages.get.queryOptions({
      input: { query: { model: keyword || undefined, app_mode: appModeFilter, scope } },
    }),
  )

  const referencesQuery = useQuery({
    ...consoleQuery.workspaces.current.modelUsages.references.get.queryOptions({
      input: {
        query: {
          provider: selected?.provider ?? '',
          model: selected?.model ?? '',
          model_type: selected?.model_type,
          app_mode: appModeFilter,
          scope,
          page: referencePage,
          limit: REFERENCE_PAGE_SIZE,
        },
      },
    }),
    enabled: selected !== null,
  })

  const models = modelsQuery.data?.data ?? []
  const references = referencesQuery.data?.data ?? []

  const handleSelect = useCallback((model: SelectedModel) => {
    setSelected(model)
    setReferencePage(1)
  }, [])

  const handleScopeChange = useCallback((nextScope: PublishStatus) => {
    setScope(nextScope)
    setReferencePage(1)
  }, [])

  /**
   * Publish state only exists for workflow-canvas app types, so narrowing to an
   * app type without one clears the state filter instead of keeping a selection
   * that can no longer be changed. This mirrors the Studio app list.
   */
  const handleAppTypeChange = useCallback((nextType: AppCategory) => {
    setAppType(nextType)
    setReferencePage(1)
    if (!supportsPublishStatusFilter(nextType)) setScope('all')
  }, [])

  return (
    <div className="relative flex h-0 shrink-0 grow flex-col overflow-hidden bg-background-body">
      <header className="flex shrink-0 flex-col gap-3 px-8 pt-4 pb-3">
        <div className="flex min-w-0 items-center gap-2">
          <Link
            href={appsHref}
            aria-label={t(($) => $.backToApps)}
            className="flex size-6 shrink-0 items-center justify-center rounded-md text-text-tertiary outline-hidden transition-colors hover:bg-state-base-hover hover:text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
          >
            <span aria-hidden className="i-ri-arrow-left-line size-4" />
          </Link>
          <h1 className="text-[18px]/[21.6px] font-semibold text-text-primary">
            {t(($) => $.title)}
          </h1>
        </div>
        <p className="max-w-3xl system-xs-regular text-text-tertiary">{t(($) => $.description)}</p>
        <div className="flex flex-wrap items-center gap-2">
          <SearchInput
            className="w-64 max-w-full"
            value={searchText}
            onValueChange={setSearchText}
            placeholder={t(($) => $.searchPlaceholder)}
            aria-label={t(($) => $.searchPlaceholder)}
          />
          <AppTypeFilter value={appType} onValueChange={handleAppTypeChange} />
          {supportsPublishStatusFilter(appType) && (
            <AppPublishFilter value={scope} onValueChange={handleScopeChange} />
          )}
        </div>
      </header>
      <div className="flex min-h-0 flex-1 max-lg:flex-col max-lg:overflow-y-auto">
        <ModelList
          models={models}
          selected={selected}
          isLoading={modelsQuery.isPending}
          isError={modelsQuery.isError}
          isFiltered={keyword.length > 0}
          onSelect={handleSelect}
          onRetry={() => void modelsQuery.refetch()}
        />
        <ReferencePanel
          selected={selected}
          references={references}
          total={referencesQuery.data?.total ?? 0}
          page={referencesQuery.data?.page ?? referencePage}
          limit={referencesQuery.data?.limit ?? REFERENCE_PAGE_SIZE}
          hasMore={referencesQuery.data?.has_more ?? false}
          isLoading={referencesQuery.isPending}
          isError={referencesQuery.isError}
          onPageChange={setReferencePage}
          onRetry={() => void referencesQuery.refetch()}
        />
      </div>
    </div>
  )
}
