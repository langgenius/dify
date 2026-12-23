'use client'

import type { KnowledgeFsOverviewInventoryResponse } from '@dify/contracts/api/console/knowledge-fs/types.gen'
import { cn } from '@langgenius/dify-ui/cn'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useAtomValueRawSync } from 'jotai'
import { useTranslation } from 'react-i18next'
import { EmptyInline, OverviewErrorInline, Panel } from './overview-panel'
import {
  overviewInventoryDataAtom,
  overviewInventoryErrorAtom,
  overviewInventoryPendingAtom,
  overviewShowEmptyModulesAtom,
  overviewShowIndexingAtom,
} from './state'

export function InventoryPanel() {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeOverview'])
  const empty = useAtomValueRawSync(overviewShowEmptyModulesAtom)
  const error = useAtomValueRawSync(overviewInventoryErrorAtom)
  const indexing = useAtomValueRawSync(overviewShowIndexingAtom)
  const inventory: KnowledgeFsOverviewInventoryResponse | undefined =
    useAtomValueRawSync(overviewInventoryDataAtom)
  const loading = useAtomValueRawSync(overviewInventoryPendingAtom)
  const categories = [
    {
      color: 'bg-util-colors-blue-blue-500',
      segment: 'border-util-colors-blue-blue-500 bg-util-colors-blue-blue-100',
      label: t(($) => $['overview.webCrawl'], { ns: 'knowledgeOverview' }),
      value: inventory?.source_categories.crawl ?? 0,
    },
    {
      color: 'bg-util-colors-green-green-500',
      segment: 'border-util-colors-green-green-500 bg-util-colors-green-green-100',
      label: t(($) => $['overview.onlineDocuments'], { ns: 'knowledgeOverview' }),
      value: inventory?.source_categories.online_documents ?? 0,
    },
    {
      color: 'bg-util-colors-purple-purple-500',
      segment: 'border-util-colors-purple-purple-500 bg-util-colors-purple-purple-100',
      label: t(($) => $['overview.onlineDrives'], { ns: 'knowledgeOverview' }),
      value: inventory?.source_categories.online_drives ?? 0,
    },
    {
      color: 'bg-util-colors-orange-orange-500',
      segment: 'border-util-colors-orange-orange-500 bg-util-colors-orange-orange-50',
      label: t(($) => $['overview.uploads'], { ns: 'knowledgeOverview' }),
      value: inventory?.source_categories.uploads ?? 0,
    },
  ]
  const categoryTotal = categories.reduce((total, category) => total + category.value, 0)
  const visibleCategories = categories.filter((category) => category.value > 0)

  if (error)
    return (
      <section className="flex h-68.75 min-w-0 flex-col gap-2 pt-6">
        <h2 className="text-[15px] leading-6 font-medium text-text-secondary">
          {t(($) => $['overview.inventory'], { ns: 'knowledgeOverview' })}
        </h2>
        <Panel className="flex h-54.75 border border-components-panel-border p-4 shadow-none">
          <OverviewErrorInline />
        </Panel>
      </section>
    )

  if (empty)
    return (
      <section className={cn('flex min-w-0 flex-col gap-2 pt-6', indexing ? 'h-65' : 'h-68.75')}>
        <h2 className="text-[15px] leading-6 font-medium text-text-secondary">
          {t(($) => $['overview.inventory'], { ns: 'knowledgeOverview' })}
        </h2>
        <Panel
          className={cn(
            'flex border border-components-panel-border p-4 shadow-none',
            indexing ? 'h-51' : 'h-54.75',
          )}
        >
          <EmptyInline
            icon="i-ri-file-text-line"
            title={
              indexing
                ? t(($) => $['overview.indexingInProgress'], { ns: 'knowledgeOverview' })
                : t(($) => $.documentsEmptyTitle)
            }
            description={
              indexing
                ? t(($) => $['overview.indexingInProgressDescription'], { ns: 'knowledgeOverview' })
                : t(($) => $.documentsEmptyDescription)
            }
          />
        </Panel>
      </section>
    )

  return (
    <section className="flex min-w-0 flex-col gap-2 pt-6">
      <h2 className="flex h-6 items-center text-[15px] leading-6 font-medium text-text-secondary">
        {t(($) => $['overview.inventory'], { ns: 'knowledgeOverview' })}
      </h2>
      <Panel className="overflow-hidden border border-divider-subtle p-4 shadow-none">
        {loading ? (
          <Skeleton className="h-6" />
        ) : (
          <div
            className="flex h-6 gap-0.5 overflow-hidden"
            aria-label={t(($) => $['overview.sources'], { ns: 'knowledgeOverview' })}
          >
            {visibleCategories.map((category) => (
              <span
                key={category.label}
                className={cn('border-s-4', category.segment)}
                style={{
                  width: categoryTotal ? `${(category.value / categoryTotal) * 100}%` : '0%',
                }}
              />
            ))}
          </div>
        )}
        <ul className="mt-2.5 flex min-h-3.75 flex-wrap gap-x-4 gap-y-1">
          {categories.map((category) => (
            <li
              key={category.label}
              className="flex items-center gap-1.5 text-[12px] leading-3.75 font-normal text-text-tertiary"
            >
              <span aria-hidden className={cn('size-2 rounded-full', category.color)} />
              {category.label}
              {loading ? (
                <SkeletonText className="w-2" />
              ) : (
                <span className="font-semibold text-text-secondary">{category.value}</span>
              )}
            </li>
          ))}
        </ul>
      </Panel>
    </section>
  )
}
