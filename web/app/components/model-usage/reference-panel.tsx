'use client'

import type { ModelUsageReferenceResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { TFunction } from 'i18next'
import type { SelectedModel } from './types'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { useTranslation } from 'react-i18next'
import { AppTypeLabel } from '@/app/components/app/type-selector'
import { AppPublishStatus } from '@/app/components/apps/app-publish-status'
import { isWorkflowAppMode } from '@/app/components/apps/app-type'
import AppIcon from '@/app/components/base/app-icon'
import Link from '@/next/link'

type ReferencePanelProps = {
  selected: SelectedModel | null
  references: ModelUsageReferenceResponse[]
  total: number
  page: number
  limit: number
  hasMore: boolean
  isLoading: boolean
  isError: boolean
  onPageChange: (page: number) => void
  onRetry: () => void
}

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
      aria-labelledby="model-usage-references-heading"
      className="flex min-w-0 flex-1 flex-col overflow-hidden"
    >
      <div className="flex h-12 shrink-0 items-center gap-3 px-5">
        <h2 id="model-usage-references-heading" className="system-sm-semibold text-text-primary">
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

function referenceKey(reference: ModelUsageReferenceResponse) {
  return `${reference.app_id}:${reference.node_id}:${reference.kind}:${reference.published}`
}

function ReferenceRow({ reference }: { reference: ModelUsageReferenceResponse }) {
  const { t } = useTranslation(['modelUsage'])

  return (
    <li className="group flex items-start rounded-lg transition-colors hover:bg-state-base-hover">
      <Link
        href={appEditorHref(reference)}
        className="flex min-w-0 flex-1 items-start gap-3 rounded-lg px-3 py-2.5 outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
      >
        <AppIcon
          size="small"
          icon={{
            icon_type: reference.icon_type,
            icon: reference.icon,
            icon_background: reference.icon_background,
          }}
        />
        <span className="min-w-0 flex-1">
          <span className="flex min-w-0 flex-wrap items-center gap-1.5">
            <span className="truncate system-sm-medium text-text-primary">
              {reference.app_name}
            </span>
            <span className="shrink-0 system-2xs-medium-uppercase text-text-tertiary">
              <AppTypeLabel type={reference.app_mode} />
              {isWorkflowAppMode(reference.app_mode) && !reference.published && (
                <>
                  <span aria-hidden="true"> · </span>
                  <AppPublishStatus id={`${referenceKey(reference)}-publish-status`} />
                </>
              )}
            </span>
            {reference.dynamic && <Badge size="xs">{t(($) => $['references.dynamic'])}</Badge>}
          </span>
          {isWorkflowAppMode(reference.app_mode) && (
            <span className="mt-0.5 flex min-w-0 items-center gap-1.5 system-xs-regular text-text-tertiary">
              <span className="truncate">
                {reference.node_title || nodeTypeLabel(reference.node_type, t)}
              </span>
              {reference.kind !== 'llm' && (
                <>
                  <span aria-hidden>·</span>
                  <span className="shrink-0">{kindLabel(reference.kind, t)}</span>
                </>
              )}
            </span>
          )}
        </span>
        <span
          aria-hidden
          className="mt-1 i-ri-arrow-right-up-line size-3.5 shrink-0 text-text-quaternary group-hover:text-text-tertiary"
        />
        <span className="sr-only">{t(($) => $['references.open'])}</span>
      </Link>
      {reference.dynamic && (
        <span className="shrink-0 pe-2 pt-2">
          <Infotip>
            <InfotipTrigger aria-label={t(($) => $['references.dynamicLabel'])} />
            <InfotipContent className="max-w-60">
              {t(($) => $['references.dynamicDescription'])}
            </InfotipContent>
          </Infotip>
        </span>
      )}
    </li>
  )
}

type Translate = TFunction<['modelUsage']>

/**
 * Workflow-canvas apps open their graph; the app types without a workflow open
 * the configuration page that owns their model setting.
 */
function appEditorHref(reference: ModelUsageReferenceResponse) {
  return isWorkflowAppMode(reference.app_mode)
    ? `/app/${reference.app_id}/workflow`
    : `/app/${reference.app_id}/configuration`
}

function nodeTypeLabel(nodeType: string, t: Translate) {
  switch (nodeType) {
    case 'llm':
      return t(($) => $['nodeType.llm'])
    case 'question-classifier':
      return t(($) => $['nodeType.question-classifier'])
    case 'parameter-extractor':
      return t(($) => $['nodeType.parameter-extractor'])
    case 'knowledge-retrieval':
      return t(($) => $['nodeType.knowledge-retrieval'])
    case 'agent':
      return t(($) => $['nodeType.agent'])
    default:
      return nodeType
  }
}

function kindLabel(kind: ModelUsageReferenceResponse['kind'], t: Translate) {
  switch (kind) {
    case 'agent':
      return t(($) => $['kind.agent'])
    case 'metadata':
      return t(($) => $['kind.metadata'])
    case 'rerank':
      return t(($) => $['kind.rerank'])
    case 'llm':
      return t(($) => $['kind.llm'])
  }
}

function ReferencePlaceholder() {
  const { t } = useTranslation(['modelUsage'])

  return (
    <div className="flex h-full flex-col items-center justify-center gap-1 px-6 py-10 text-center">
      <span aria-hidden className="mb-1 i-ri-arrow-left-line size-5 text-text-quaternary" />
      <p className="system-sm-medium text-text-secondary">{t(($) => $['references.select'])}</p>
    </div>
  )
}

function ReferenceEmpty() {
  const { t } = useTranslation(['modelUsage'])

  return (
    <div className="flex h-full flex-col items-center justify-center gap-1 px-6 py-10 text-center">
      <p className="system-sm-medium text-text-secondary">{t(($) => $['references.empty'])}</p>
      <p className="system-xs-regular text-text-tertiary">
        {t(($) => $['references.emptyDescription'])}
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
