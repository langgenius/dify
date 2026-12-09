'use client'

import type { ModelTypeFilterValue } from './model-type-filter'
import type { SelectedModel } from './types'
import { useQuery } from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SearchInput } from '@/app/components/base/search-input'
import Link from '@/next/link'
import { consoleQuery } from '@/service/console'
import { ModelList } from './model-list'
import { ModelTypeFilter } from './model-type-filter'
import { ReferencePanel } from './reference-panel'

const REFERENCE_PAGE_SIZE = 20
const SEARCH_DEBOUNCE_MS = 250

export default function KnowledgeModelUsagePage() {
  const { t } = useTranslation(['modelUsage'])
  const [searchText, setSearchText] = useState('')
  const keyword = useDebouncedValue(searchText.trim(), SEARCH_DEBOUNCE_MS)
  const [modelType, setModelType] = useState<ModelTypeFilterValue>('all')
  const [selected, setSelected] = useState<SelectedModel | null>(null)
  const [referencePage, setReferencePage] = useState(1)

  // The type filter's "all" is the absence of a filter, not a model type.
  const modelTypeFilter = modelType === 'all' ? undefined : modelType

  const modelsQuery = useQuery(
    consoleQuery.workspaces.current.knowledgeModelUsages.get.queryOptions({
      input: { query: { model: keyword || undefined, model_type: modelTypeFilter } },
    }),
  )

  const referencesQuery = useQuery({
    ...consoleQuery.workspaces.current.knowledgeModelUsages.references.get.queryOptions({
      input: {
        query: {
          provider: selected?.provider ?? '',
          model: selected?.model ?? '',
          model_type: selected?.model_type,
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

  const handleModelTypeChange = useCallback((nextType: ModelTypeFilterValue) => {
    setModelType(nextType)
    setReferencePage(1)
  }, [])

  return (
    <div className="flex h-0 min-h-0 shrink-0 grow flex-col overflow-hidden bg-background-body">
      <header className="flex shrink-0 flex-col gap-3 px-8 pt-4 pb-3">
        <div className="flex min-w-0 items-center gap-2">
          <Link
            href="/datasets"
            aria-label={t(($) => $['knowledge.back'])}
            className="flex size-6 shrink-0 items-center justify-center rounded-md text-text-tertiary outline-hidden transition-colors hover:bg-state-base-hover hover:text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
          >
            <span aria-hidden className="i-ri-arrow-left-line size-4" />
          </Link>
          <h1 className="text-[18px]/[21.6px] font-semibold text-text-primary">
            {t(($) => $.title)}
          </h1>
        </div>
        <p className="max-w-3xl system-xs-regular text-text-tertiary">
          {t(($) => $['knowledge.description'])}
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <SearchInput
            className="w-64 max-w-full"
            value={searchText}
            onValueChange={setSearchText}
            placeholder={t(($) => $.searchPlaceholder)}
            aria-label={t(($) => $.searchPlaceholder)}
          />
          <ModelTypeFilter value={modelType} onValueChange={handleModelTypeChange} />
        </div>
      </header>
      <div className="flex min-h-0 flex-1 max-lg:flex-col max-lg:overflow-y-auto">
        <ModelList
          models={models}
          selected={selected}
          isLoading={modelsQuery.isPending}
          isError={modelsQuery.isError}
          isFiltered={keyword.length > 0 || modelType !== 'all'}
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
