'use client'

import type { KnowledgeModelUsageReferenceResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { TFunction } from 'i18next'
import type { SelectedModel } from './types'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import Link from '@/next/link'

type ReferencePanelProps = {
  selected: SelectedModel | null
  references: KnowledgeModelUsageReferenceResponse[]
  total: number
  page: number
  limit: number
  hasMore: boolean
  isLoading: boolean
  isError: boolean
  onPageChange: (page: number) => void
  onRetry: () => void
}

type Translate = TFunction<['modelUsage']>

export function ReferencePanel({
  selected,
  references,
  total,
  page,
  limit,
  hasMore,
  isLoading,
  isError,
  onPageChange,
  onRetry,
}: ReferencePanelProps) {
  const { t } = useTranslation(['modelUsage'])
  const from = total === 0 ? 0 : (page - 1) * limit + 1
  const to = Math.min(page * limit, total)

  return (
    <section
      aria-labelledby="knowledge-model-usage-references-heading"
      className="flex min-w-0 flex-1 flex-col overflow-hidden"
    >
      <div className="flex h-12 shrink-0 items-center gap-3 px-5">
        <h2
          id="knowledge-model-usage-references-heading"
          className="system-sm-semibold text-text-primary"
        >
          {t(($) => $['references.title'])}
        </h2>
        {selected && (
          <span className="min-w-0 truncate system-xs-regular text-text-tertiary">
            {selected.model}
          </span>
        )}
        {!isLoading && selected && total > 0 && (
          <span className="ms-auto shrink-0 system-xs-regular text-text-tertiary tabular-nums">
            {t(($) => $['references.count'], { count: total })}
          </span>
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-4">
        {!selected ? <ReferencePlaceholder /> : null}
        {selected && isError ? <ReferenceError onRetry={onRetry} /> : null}
        {selected && !isError && isLoading ? <ReferenceSkeleton /> : null}
        {selected && !isError && !isLoading && references.length === 0 ? <ReferenceEmpty /> : null}
        {selected && !isError && !isLoading && references.length > 0 ? (
          <ul className="space-y-1">
            {references.map((reference) => (
              <ReferenceRow key={referenceKey(reference)} reference={reference} />
            ))}
          </ul>
        ) : null}
      </div>
      {selected && total > 0 && (
        <div className="flex h-12 shrink-0 items-center justify-between gap-3 border-t border-divider-regular px-5">
          <span className="system-xs-regular text-text-tertiary tabular-nums">
            {t(($) => $['pagination.summary'], { from, to, total })}
          </span>
          <div className="flex items-center gap-2">
            <Button
              variant="secondary"
              size="small"
              disabled={page <= 1 || isLoading}
              onClick={() => onPageChange(page - 1)}
            >
              {t(($) => $['pagination.previous'])}
            </Button>
            <Button
              variant="secondary"
              size="small"
              disabled={!hasMore || isLoading}
              onClick={() => onPageChange(page + 1)}
            >
              {t(($) => $['pagination.next'])}
            </Button>
          </div>
        </div>
      )}
    </section>
  )
}

function referenceKey(reference: KnowledgeModelUsageReferenceResponse) {
  return `${reference.dataset_id}:${reference.model_type}`
}

/**
 * A knowledge base opens its settings page, which is the editor that owns both
 * the embedding model and the retrieval reranking model.
 */
function datasetSettingsHref(reference: KnowledgeModelUsageReferenceResponse) {
  return `/datasets/${reference.dataset_id}/settings`
}

function modelTypeLabel(
  modelType: KnowledgeModelUsageReferenceResponse['model_type'],
  t: Translate,
) {
  switch (modelType) {
    case 'llm':
      return t(($) => $['kind.summaryIndex'])
    case 'rerank':
      return t(($) => $['kind.rerank'])
    case 'text-embedding':
      return t(($) => $['kind.embedding'])
  }
}

function ReferenceRow({ reference }: { reference: KnowledgeModelUsageReferenceResponse }) {
  const { t } = useTranslation(['modelUsage'])

  return (
    <li className="group flex items-start rounded-lg transition-colors hover:bg-state-base-hover">
      <Link
        href={datasetSettingsHref(reference)}
        className="flex min-w-0 flex-1 items-start gap-3 rounded-lg px-3 py-2.5 outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
      >
        <AppIcon
          size="small"
          icon={{
            icon_type: reference.icon_type,
            icon: reference.icon,
            icon_background: reference.icon_background,
            icon_url: reference.icon_url,
          }}
        />
        <span className="min-w-0 flex-1">
          <span className="flex min-w-0 flex-wrap items-center gap-1.5">
            <span className="truncate system-sm-medium text-text-primary">
              {reference.dataset_name}
            </span>
            <Badge size="xs">{modelTypeLabel(reference.model_type, t)}</Badge>
          </span>
        </span>
        <span
          aria-hidden
          className="mt-1 i-ri-arrow-right-up-line size-3.5 shrink-0 text-text-quaternary group-hover:text-text-tertiary"
        />
        <span className="sr-only">{t(($) => $['knowledge.references.open'])}</span>
      </Link>
    </li>
  )
}

function ReferencePlaceholder() {
  const { t } = useTranslation(['modelUsage'])

  return (
    <div className="flex h-full flex-col items-center justify-center gap-1 px-6 py-10 text-center">
      <span aria-hidden className="mb-1 i-ri-arrow-left-line size-5 text-text-quaternary" />
      <p className="system-sm-medium text-text-secondary">
        {t(($) => $['knowledge.references.select'])}
      </p>
    </div>
  )
}

function ReferenceEmpty() {
  const { t } = useTranslation(['modelUsage'])

  return (
    <div className="flex h-full flex-col items-center justify-center gap-1 px-6 py-10 text-center">
      <p className="system-sm-medium text-text-secondary">{t(($) => $['references.empty'])}</p>
      <p className="system-xs-regular text-text-tertiary">
        {t(($) => $['knowledge.references.emptyDescription'])}
      </p>
    </div>
  )
}

function ReferenceError({ onRetry }: { onRetry: () => void }) {
  const { t } = useTranslation(['modelUsage'])

  return (
    <div className="flex h-full flex-col items-center justify-center gap-2 px-6 py-10 text-center">
      <p className="system-sm-medium text-text-secondary">{t(($) => $['error.title'])}</p>
      <Button variant="secondary" size="small" onClick={onRetry}>
        {t(($) => $['error.retry'])}
      </Button>
    </div>
  )
}

const REFERENCE_SKELETON_ROWS = ['first', 'second', 'third', 'fourth', 'fifth'] as const

function ReferenceSkeleton() {
  return (
    <div className="space-y-1 px-1" aria-hidden>
      {REFERENCE_SKELETON_ROWS.map((row) => (
        <div key={row} className="h-14 animate-pulse rounded-lg bg-background-default-subtle" />
      ))}
    </div>
  )
}
