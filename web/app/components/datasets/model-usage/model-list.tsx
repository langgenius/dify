'use client'

import type { KnowledgeModelUsageSummaryResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { TFunction } from 'i18next'
import type { SelectedModel } from './types'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { providerShortName } from '@/app/components/model-usage/utils'

type ModelListProps = {
  models: KnowledgeModelUsageSummaryResponse[]
  selected: SelectedModel | null
  isLoading: boolean
  isError: boolean
  isFiltered: boolean
  onSelect: (model: SelectedModel) => void
  onRetry: () => void
}

type Translate = TFunction<['modelUsage']>

function modelKey(model: SelectedModel) {
  return `${model.provider}/${model.model}/${model.model_type}`
}

function modelTypeLabel(modelType: SelectedModel['model_type'], t: Translate) {
  switch (modelType) {
    case 'llm':
      return t(($) => $['kind.summaryIndex'])
    case 'rerank':
      return t(($) => $['kind.rerank'])
    case 'text-embedding':
      return t(($) => $['kind.embedding'])
  }
}

export function ModelList({
  models,
  selected,
  isLoading,
  isError,
  isFiltered,
  onSelect,
  onRetry,
}: ModelListProps) {
  const { t } = useTranslation(['modelUsage'])

  return (
    <section
      aria-labelledby="knowledge-model-usage-models-heading"
      className="flex w-105 shrink-0 flex-col overflow-hidden border-e border-divider-regular max-lg:max-h-80 max-lg:w-full max-lg:border-e-0 max-lg:border-b"
    >
      <div className="flex h-12 shrink-0 items-center justify-between px-5">
        <h2
          id="knowledge-model-usage-models-heading"
          className="system-sm-semibold text-text-primary"
        >
          {t(($) => $['models.title'])}
        </h2>
        {!isLoading && (
          <span className="system-xs-regular text-text-tertiary tabular-nums">{models.length}</span>
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-4">
        {isLoading ? <ModelListSkeleton /> : null}
        {!isLoading && isError ? <ModelListError onRetry={onRetry} /> : null}
        {!isLoading && !isError && models.length === 0 ? (
          <ModelListEmpty isFiltered={isFiltered} />
        ) : null}
        {!isLoading && !isError && models.length > 0 ? (
          <ul className="space-y-0.5">
            {models.map((model) => {
              const isSelected =
                selected?.provider === model.provider &&
                selected.model === model.model &&
                selected.model_type === model.model_type
              return (
                <li key={modelKey(model)}>
                  <button
                    type="button"
                    aria-pressed={isSelected}
                    onClick={() =>
                      onSelect({
                        provider: model.provider,
                        model: model.model,
                        model_type: model.model_type,
                      })
                    }
                    className={cn(
                      'flex w-full items-start gap-2 rounded-lg px-3 py-2.5 text-start outline-hidden transition-colors',
                      'focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
                      isSelected ? 'bg-state-accent-hover' : 'hover:bg-state-base-hover',
                    )}
                  >
                    <span className="min-w-0 flex-1">
                      <span className="flex min-w-0 items-center gap-1.5">
                        <span className="truncate system-sm-medium text-text-primary">
                          {model.model}
                        </span>
                        <Badge size="xs">{modelTypeLabel(model.model_type, t)}</Badge>
                      </span>
                      <span className="mt-0.5 flex min-w-0 items-center gap-1.5 system-xs-regular text-text-tertiary">
                        <span className="truncate">{providerShortName(model.provider)}</span>
                        <span aria-hidden>·</span>
                        <span className="shrink-0 tabular-nums">
                          {t(($) => $['knowledge.datasetCount'], { count: model.dataset_count })}
                        </span>
                      </span>
                    </span>
                  </button>
                </li>
              )
            })}
          </ul>
        ) : null}
      </div>
    </section>
  )
}

const MODEL_SKELETON_ROWS = ['first', 'second', 'third', 'fourth', 'fifth', 'sixth'] as const

function ModelListSkeleton() {
  return (
    <div className="space-y-1 px-1" aria-hidden>
      {MODEL_SKELETON_ROWS.map((row) => (
        <div key={row} className="h-14 animate-pulse rounded-lg bg-background-default-subtle" />
      ))}
    </div>
  )
}

function ModelListError({ onRetry }: { onRetry: () => void }) {
  const { t } = useTranslation(['modelUsage'])

  return (
    <div className="flex h-full flex-col items-center justify-center gap-2 px-6 py-10 text-center">
      <p className="system-sm-medium text-text-secondary">{t(($) => $['error.title'])}</p>
      <button
        type="button"
        onClick={onRetry}
        className="rounded-md px-2 py-1 system-xs-medium text-text-accent outline-hidden hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
      >
        {t(($) => $['error.retry'])}
      </button>
    </div>
  )
}

function ModelListEmpty({ isFiltered }: { isFiltered: boolean }) {
  const { t } = useTranslation(['modelUsage'])

  return (
    <div className="flex h-full flex-col items-center justify-center gap-1 px-6 py-10 text-center">
      <span aria-hidden className="mb-1 i-ri-stack-line size-5 text-text-quaternary" />
      <p className="system-sm-medium text-text-secondary">
        {isFiltered ? t(($) => $['models.emptyFiltered']) : t(($) => $['models.empty'])}
      </p>
      <p className="system-xs-regular text-text-tertiary">
        {isFiltered
          ? t(($) => $['models.emptyFilteredDescription'])
          : t(($) => $['knowledge.emptyDescription'])}
      </p>
    </div>
  )
}
