'use client'

import type { CheckboxProps } from '@langgenius/dify-ui/checkbox'
import type { StatusDotStatus } from '@langgenius/dify-ui/status-dot'
import type { Source, SourceDisplayStatus } from './source-models'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { Suspense, useRef } from 'react'
import { Translation, useTranslation } from 'react-i18next'
import { useFormatTimeFromNow } from '@/hooks/use-format-time-from-now'
import { knowledgeFsTaskFailureMessageKey } from '../knowledge-fs-task-error'
import { SourceProviderIcon } from './setup/fields'
import { SourceActions } from './source-actions'
import { sourceTableGridClass } from './source-list-layout'
import {
  metadataString,
  sourceLastSyncAt,
  sourceProviderDetails,
  sourceSyncPolicyTranslationKey,
} from './source-list-model'
import { sourceDisplayStatus } from './source-models'

const statusDotStatus: Record<SourceDisplayStatus, StatusDotStatus> = {
  active: 'success',
  syncing: 'normal',
  initializing: 'normal',
  disabled: 'disabled',
  error: 'error',
}

function TruncatedSourceValue({ children, className }: { children: string; className?: string }) {
  return (
    <Tooltip>
      <TooltipTrigger
        render={<span className={cn('block truncate', className)}>{children}</span>}
      />
      <TooltipContent>{children}</TooltipContent>
    </Tooltip>
  )
}

export function SourceRow({
  checked,
  ensureModelSetupReady,
  onCheckedChange,
  onEdit,
  onRemove,
  source,
}: Required<Pick<CheckboxProps, 'checked' | 'onCheckedChange'>> & {
  ensureModelSetupReady: () => Promise<boolean>
  onEdit?: () => void
  onRemove?: (row: HTMLTableRowElement | null) => void
  source: Source
}) {
  const { t } = useTranslation(['knowledgeSpace', 'dataset', 'knowledgeSources'])
  const { formatTimeFromNow } = useFormatTimeFromNow()
  const rowRef = useRef<HTMLTableRowElement>(null)
  const syncWorkflow = source.syncWorkflow
  const displayStatus = sourceDisplayStatus(source)
  const initializing = displayStatus === 'initializing'

  const provider = sourceProviderDetails(source)
  const providerName = provider.name
  const providerKind = metadataString(source.metadata, 'providerKind')
  const sourceSyncPolicy = source.syncPolicy
  const syncPolicy = sourceSyncPolicy
    ? t(($) => $[sourceSyncPolicyTranslationKey(sourceSyncPolicy)], { ns: 'knowledgeSources' })
    : metadataString(source.metadata, 'syncPolicy')
  const lastSyncAt = sourceLastSyncAt(source)
  const lastSyncTimestamp = lastSyncAt ? Date.parse(lastSyncAt) : Number.NaN
  const lastSync = Number.isNaN(lastSyncTimestamp)
    ? undefined
    : formatTimeFromNow(lastSyncTimestamp)
  const syncFailureMessageKey = knowledgeFsTaskFailureMessageKey(
    undefined,
    syncWorkflow?.lastErrorCode,
  )
  const typeLabel =
    source.type === 'connector' &&
    (providerKind === 'online-document' ||
      providerName === 'Notion' ||
      providerName === 'Google Docs' ||
      providerName === 'Confluence')
      ? t(($) => $.onlineDocuments)
      : source.type === 'connector' &&
          (providerKind === 'online-drive' ||
            providerName === 'Google Drive' ||
            providerName === 'OneDrive' ||
            providerName === 'Amazon S3')
        ? t(($) => $.onlineDrive)
        : t(($) => $[`sourceType.${source.type}`])
  const sourceIcon =
    provider.iconClass ?? (source.type === 'web' ? 'i-ri-global-line' : 'i-ri-links-line')

  return (
    <tr
      ref={rowRef}
      className={cn(
        sourceTableGridClass,
        'relative rounded-lg border border-divider-subtle p-4 @min-[768px]/knowledge-content:min-h-12.5 @min-[768px]/knowledge-content:rounded-none @min-[768px]/knowledge-content:border-x-0 @min-[768px]/knowledge-content:border-b-0 @min-[768px]/knowledge-content:px-0 @min-[768px]/knowledge-content:py-2',
        displayStatus === 'disabled' && '[&>td:not(:first-child)]:opacity-60',
      )}
    >
      <td className="absolute inset-s-4 top-4 @min-[768px]/knowledge-content:static @min-[768px]/knowledge-content:row-span-2 @min-[768px]/knowledge-content:flex @min-[768px]/knowledge-content:items-center @min-[960px]/knowledge-content:row-span-1">
        <Checkbox aria-label={source.name} checked={checked} onCheckedChange={onCheckedChange} />
      </td>
      <td className="col-span-2 min-w-0 ps-7 pe-8 @min-[768px]/knowledge-content:col-span-1 @min-[768px]/knowledge-content:col-start-2 @min-[768px]/knowledge-content:row-start-1 @min-[768px]/knowledge-content:flex @min-[768px]/knowledge-content:items-center @min-[768px]/knowledge-content:p-0">
        <div className="flex min-w-0 items-center gap-2.5">
          <SourceProviderIcon className="size-4.5" fallbackIcon={sourceIcon} />
          <TruncatedSourceValue className="text-[13px] leading-4.25 font-medium text-text-primary">
            {source.name}
          </TruncatedSourceValue>
        </div>
      </td>
      <td className="min-w-0 @min-[768px]/knowledge-content:col-start-2 @min-[768px]/knowledge-content:row-start-2 @min-[960px]/knowledge-content:col-start-auto @min-[960px]/knowledge-content:row-start-auto @min-[960px]/knowledge-content:flex @min-[960px]/knowledge-content:items-center">
        <p className="mb-1 text-[11px] leading-4 font-medium tracking-[0.3px] text-text-tertiary uppercase @min-[768px]/knowledge-content:hidden">
          {t(($) => $['metadata.createMetadata.type'], { ns: 'dataset' })}
        </p>
        <div className="min-w-0 text-xs leading-4 font-normal">
          <TruncatedSourceValue className="text-text-primary">
            {providerName ?? typeLabel}
          </TruncatedSourceValue>
          {providerName && (
            <TruncatedSourceValue className="mt-0.5 text-text-tertiary">
              {typeLabel}
            </TruncatedSourceValue>
          )}
        </div>
      </td>
      <td className="min-w-0 @min-[768px]/knowledge-content:col-start-3 @min-[768px]/knowledge-content:row-span-2 @min-[768px]/knowledge-content:row-start-1 @min-[768px]/knowledge-content:flex @min-[768px]/knowledge-content:items-center @min-[960px]/knowledge-content:col-start-auto @min-[960px]/knowledge-content:row-span-1 @min-[960px]/knowledge-content:row-start-auto">
        <p className="mb-1 text-[11px] leading-4 font-medium tracking-[0.3px] text-text-tertiary uppercase @min-[768px]/knowledge-content:hidden">
          {t(($) => $.statusColumn)}
        </p>
        <span
          role="status"
          className={cn(
            'inline-flex min-w-0 items-center gap-1.5 text-xs leading-4 font-medium text-text-primary',
            (displayStatus === 'syncing' || initializing) && 'text-text-accent',
          )}
        >
          {initializing ? (
            <span
              aria-hidden
              className="i-ri-loader-4-line size-3.5 shrink-0 animate-spin motion-reduce:animate-none"
            />
          ) : (
            <StatusDot
              status={statusDotStatus[displayStatus]}
              className={cn(
                'shrink-0',
                displayStatus === 'syncing' && 'animate-pulse motion-reduce:animate-none',
              )}
            />
          )}
          <span className="sr-only">{source.name}: </span>
          {t(($) => $[`sourceStatus.${displayStatus}`])}
          {displayStatus === 'error' && syncFailureMessageKey && (
            <Suspense fallback={null}>
              <Translation ns={['knowledgeErrors']}>
                {(tError) => (
                  <Infotip>
                    <InfotipTrigger
                      aria-label={tError(($) => $[syncFailureMessageKey])}
                      iconVariant="information"
                    />
                    <InfotipContent className="max-w-80">
                      {tError(($) => $[syncFailureMessageKey])}
                    </InfotipContent>
                  </Infotip>
                )}
              </Translation>
            </Suspense>
          )}
        </span>
      </td>
      <td className="min-w-0 @min-[768px]/knowledge-content:hidden @min-[960px]/knowledge-content:flex @min-[960px]/knowledge-content:items-center">
        <p className="mb-1 text-[11px] leading-4 font-medium tracking-[0.3px] text-text-tertiary uppercase @min-[768px]/knowledge-content:hidden">
          {t(($) => $.syncPolicyColumn, { ns: 'knowledgeSources' })}
        </p>
        <TruncatedSourceValue className="text-xs leading-4 font-normal text-text-secondary">
          {syncPolicy ?? '—'}
        </TruncatedSourceValue>
      </td>
      <td className="min-w-0 text-xs leading-4 font-normal text-text-secondary @min-[768px]/knowledge-content:col-start-4 @min-[768px]/knowledge-content:row-span-2 @min-[768px]/knowledge-content:row-start-1 @min-[768px]/knowledge-content:flex @min-[768px]/knowledge-content:items-center @min-[960px]/knowledge-content:col-start-auto @min-[960px]/knowledge-content:row-span-1 @min-[960px]/knowledge-content:row-start-auto">
        <p className="mb-1 text-[11px] leading-4 font-medium tracking-[0.3px] text-text-tertiary uppercase @min-[768px]/knowledge-content:hidden">
          {t(($) => $.lastSyncColumn, { ns: 'knowledgeSources' })}
        </p>
        {displayStatus === 'syncing' && syncWorkflow ? (
          <span className="inline-flex min-w-0 items-center gap-1.5 text-text-accent">
            <span
              aria-hidden
              className="i-ri-loader-4-line size-3.5 animate-spin motion-reduce:animate-none"
            />
            {t(($) => $.sourceSyncProgress, {
              ns: 'knowledgeSources',
              completed:
                syncWorkflow.progressCompleted +
                syncWorkflow.progressFailed +
                syncWorkflow.progressSkipped,
              total: syncWorkflow.progressTotal ?? '—',
            })}
          </span>
        ) : (
          <TruncatedSourceValue>{lastSync ?? '—'}</TruncatedSourceValue>
        )}
      </td>
      <td className="absolute inset-e-2.5 top-2.5 text-end @min-[768px]/knowledge-content:static @min-[768px]/knowledge-content:col-start-5 @min-[768px]/knowledge-content:row-span-2 @min-[768px]/knowledge-content:row-start-1 @min-[768px]/knowledge-content:flex @min-[768px]/knowledge-content:items-center @min-[960px]/knowledge-content:col-start-auto @min-[960px]/knowledge-content:row-span-1 @min-[960px]/knowledge-content:row-start-auto">
        <div className="flex items-center justify-end gap-0.5">
          <SourceActions
            source={source}
            ensureModelSetupReady={ensureModelSetupReady}
            onEdit={onEdit}
            onRemove={onRemove ? () => onRemove(rowRef.current) : undefined}
          />
        </div>
      </td>
    </tr>
  )
}
