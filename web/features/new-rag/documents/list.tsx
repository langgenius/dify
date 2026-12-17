'use client'

import type { DocumentDisplayStatus } from './model'
import type { LogicalDocument } from './models'
import type { DocumentFilter } from './query-state'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle, DialogTrigger } from '@langgenius/dify-ui/dialog'
import {
  Popover,
  PopoverContent,
  PopoverDescription,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useAtomValueRawSync, useSetAtom } from 'jotai'
import { memo, Suspense, useEffect, useMemo, useRef, useState } from 'react'
import { Translation, useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { SearchInput } from '@/app/components/base/search-input'
import { PlanLimitDialog } from '@/app/components/billing/plan-limit/dialog'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { knowledgeFsUploadEnabledAtom } from '@/features/knowledge-fs-availability/state'
import { canManageDowngradeBilling } from '@/features/subscription-downgrade/upgrade-permission'
import { useFormatTimeFromNow } from '@/hooks/use-format-time-from-now'
import Link from '@/next/link'
import { newKnowledgeDocumentDetailPath } from '../routes'
import { DocumentActionsMenu } from './actions-menu'
import { DocumentBulkActionsToolbar } from './bulk/toolbar'
import { DocumentPermissionRecoveryBulkRegion } from './permission-recovery/recovery-boundary'
import {
  documentFilterAtom,
  documentMetadataAtom,
  documentSearchAtom,
  documentsKnowledgeSpaceIdAtom,
  documentUploadAtom,
} from './state/inputs'
import { documentsQueryFetchNextPageAtom, sourcesQueryFetchNextPageAtom } from './state/queries'
import {
  createDocumentRowSourceFactsAtom,
  createDocumentRowStatusFactsAtom,
  documentListPaginationAtom,
  documentRenderWindowIdentityAtom,
  documentsToolbarFactsAtom,
  documentTableContentFactsAtom,
  taskTriggerFactsAtom,
} from './state/results'
import { documentCanWriteAtom } from './state/runtime'
import { documentTasksOpenAtom } from './state/scoped'
import {
  createDocumentRowSelectionFactsAtom,
  documentTableSelectionFactsAtom,
  toggleAllFilteredDocumentsAtom,
  toggleDocumentSelectionAtom,
} from './state/selection'
import {
  documentUploadAvailability,
  documentUploadingAtom,
  documentUploadPreviewRestrictedAtom,
} from './state/upload'
import { DocumentGraphStatus } from './tasks/graph-status'

const DOCUMENT_RENDER_BATCH_SIZE = 100
const PARTIAL_RESULTS_DESCRIPTION_ID = 'partial-document-results'

const statusIconClass: Record<DocumentDisplayStatus, string> = {
  ready: 'i-ri-check-line text-text-success',
  queued: 'i-ri-time-line text-text-tertiary',
  processing: 'i-ri-loader-2-line animate-spin text-text-accent motion-reduce:animate-none',
  failed: 'i-ri-error-warning-fill text-text-destructive',
  disabled: 'i-ri-indeterminate-circle-line text-text-tertiary',
}

const statusTextClass: Record<DocumentDisplayStatus, string> = {
  ready: 'font-normal text-text-secondary',
  queued: 'font-normal text-text-tertiary',
  processing: 'font-medium text-text-accent',
  failed: 'font-medium text-text-destructive',
  disabled: 'font-medium text-text-tertiary',
}

function DocumentStatus({
  failureReason,
  status,
}: {
  failureReason?: string
  status: DocumentDisplayStatus
}) {
  const { t } = useTranslation(['knowledgeSpace'])
  const statusLabel = t(($) => $[`documentStatus.${status}`])
  const content = (
    <>
      <span
        aria-hidden
        className={cn(status === 'processing' ? 'size-4' : 'size-3.5', statusIconClass[status])}
      />
      {statusLabel}
    </>
  )
  const className = cn(
    'inline-flex items-center gap-1.5 text-xs leading-4',
    statusTextClass[status],
  )

  if (status !== 'failed' || !failureReason) return <span className={className}>{content}</span>

  return (
    <Popover>
      <PopoverTrigger
        openOnHover
        render={
          <button
            type="button"
            aria-label={`${statusLabel}: ${failureReason}`}
            className={cn(className, 'rounded-sm text-start')}
          >
            {content}
          </button>
        }
      />
      <PopoverContent side="top" className="max-w-80 px-3 py-2">
        <PopoverDescription className="system-xs-regular wrap-break-word whitespace-pre-wrap text-text-tertiary">
          {failureReason}
        </PopoverDescription>
      </PopoverContent>
    </Popover>
  )
}

function TaskTrigger() {
  const { t } = useTranslation(['knowledgeDocuments'])
  const setTasksOpen = useSetAtom(documentTasksOpenAtom)
  const { activeTaskCount, attentionTaskCount, hasTaskError, historyIncomplete } =
    useAtomValueRawSync(taskTriggerFactsAtom)
  const incompleteTaskHistoryHint = historyIncomplete
    ? ` · ${t(($) => $.taskHistoryIncomplete, { ns: 'knowledgeDocuments' })}`
    : ''
  const attentionTaskBadge =
    attentionTaskCount || historyIncomplete
      ? `${attentionTaskCount}${historyIncomplete ? '+' : ''}`
      : undefined
  const tasksButtonLabel = `${
    attentionTaskCount || historyIncomplete
      ? t(($) => $.tasksWithAttention, { ns: 'knowledgeDocuments', count: attentionTaskCount })
      : t(($) => $.tasks, { ns: 'knowledgeDocuments' })
  }${incompleteTaskHistoryHint}`
  const tasksLiveStatus = `${
    hasTaskError
      ? t(($) => $.taskAttentionErrorCount, { ns: 'knowledgeDocuments', count: attentionTaskCount })
      : attentionTaskCount || historyIncomplete
        ? t(($) => $.taskAttentionCount, { ns: 'knowledgeDocuments', count: attentionTaskCount })
        : t(($) => $.taskAttentionClear, { ns: 'knowledgeDocuments' })
  }${incompleteTaskHistoryHint}`

  return (
    <>
      <Button
        aria-label={tasksButtonLabel}
        className="gap-1 ps-3"
        data-has-error={hasTaskError}
        onClick={() => setTasksOpen(true)}
      >
        <span
          aria-hidden
          className={cn(
            'size-4',
            activeTaskCount ? 'i-ri-loader-2-line animate-spin' : 'i-ri-task-line',
            activeTaskCount && 'motion-reduce:animate-none',
          )}
        />
        {t(($) => $.tasks, { ns: 'knowledgeDocuments' })}
        {attentionTaskBadge && (
          <span
            aria-hidden
            className={cn(
              'flex min-w-4 items-center justify-center rounded px-1 system-2xs-medium',
              hasTaskError
                ? 'bg-state-destructive-hover text-text-destructive'
                : 'bg-state-accent-hover text-text-accent',
            )}
          >
            {attentionTaskBadge}
          </span>
        )}
      </Button>
      <span className="sr-only" role="status" aria-live="polite">
        {tasksLiveStatus}
      </span>
    </>
  )
}

function DocumentSelectionCell({ document }: { document: LogicalDocument }) {
  const selectionFactsAtom = useMemo(
    () => createDocumentRowSelectionFactsAtom(document.id),
    [document.id],
  )
  const { canSelect, readOnlyReasonId, resultsIncomplete, selected, selectionDisabled } =
    useAtomValueRawSync(selectionFactsAtom)
  const onSelectedChange = useSetAtom(toggleDocumentSelectionAtom)
  const titleId = `new-document-${document.id}`

  return (
    <td className="w-10 align-middle">
      <Checkbox
        className="flex"
        checked={selected}
        disabled={selectionDisabled || document.status === 'deleting'}
        aria-describedby={
          selectionDisabled
            ? canSelect
              ? resultsIncomplete
                ? PARTIAL_RESULTS_DESCRIPTION_ID
                : undefined
              : readOnlyReasonId
            : undefined
        }
        aria-labelledby={titleId}
        onCheckedChange={() => onSelectedChange(document.id)}
      />
    </td>
  )
}

function DocumentTitleCell({ document }: { document: LogicalDocument }) {
  const knowledgeSpaceId = useAtomValueRawSync(documentsKnowledgeSpaceIdAtom)
  const documentHref = newKnowledgeDocumentDetailPath(knowledgeSpaceId, document.id)
  const revision = document.activeRevision ?? document.active?.revision

  return (
    <td className="min-w-0 pe-3 align-middle sm:min-w-72 sm:pe-6">
      <div className="flex min-w-0 items-center gap-2.5">
        <span aria-hidden className="i-ri-file-text-line size-4.5 shrink-0 text-text-tertiary" />
        <Link
          id={`new-document-${document.id}`}
          className="truncate rounded text-[13px] leading-4.25 font-medium text-text-primary hover:text-text-accent focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
          href={documentHref}
        >
          {document.title}
        </Link>
        {revision !== undefined && <Badge size="xs">v{revision}</Badge>}
      </div>
    </td>
  )
}

function DocumentSourceCell({ documentId }: { documentId: string }) {
  const { t } = useTranslation(['knowledgeDocuments'])
  const { t: tCommon } = useTranslation(['common'])
  const sourceFactsAtom = useMemo(() => createDocumentRowSourceFactsAtom(documentId), [documentId])
  const { pending, source } = useAtomValueRawSync(sourceFactsAtom)

  return (
    <td className="hidden w-58.5 pe-6 align-middle system-xs-regular text-text-secondary lg:table-cell">
      {pending ? (
        <span className="inline-flex items-center gap-2">
          <span
            aria-hidden
            className="h-3 w-24 animate-pulse rounded bg-background-section motion-reduce:animate-none"
          />
          <span className="sr-only">{tCommon(($) => $.loading)}</span>
        </span>
      ) : (
        <span className="block truncate">
          {source ?? t(($) => $.manualUpload, { ns: 'knowledgeDocuments' })}
        </span>
      )}
    </td>
  )
}

function DocumentStatusCell({ documentId }: { documentId: string }) {
  const { t: tCommon } = useTranslation(['common'])
  const statusFactsAtom = useMemo(() => createDocumentRowStatusFactsAtom(documentId), [documentId])
  const { failureMessageKey, status, statusPending, task } = useAtomValueRawSync(statusFactsAtom)

  return (
    <td className="w-24 pe-2 align-middle sm:w-66 sm:pe-6">
      {statusPending ? (
        <span className="inline-flex items-center gap-2">
          <span
            aria-hidden
            className="h-3 w-20 animate-pulse rounded bg-background-section motion-reduce:animate-none"
          />
          <span className="sr-only">{tCommon(($) => $.loading)}</span>
        </span>
      ) : failureMessageKey ? (
        <Suspense fallback={<DocumentStatus status={status} />}>
          <Translation ns={['knowledgeErrors']}>
            {(tError) => (
              <DocumentStatus failureReason={tError(($) => $[failureMessageKey])} status={status} />
            )}
          </Translation>
        </Suspense>
      ) : (
        <DocumentStatus status={status} />
      )}
      {!statusPending && status === 'ready' && task && <DocumentGraphStatus task={task} />}
    </td>
  )
}

function DocumentUpdatedCell({ updatedAt }: { updatedAt: string }) {
  const { formatTimeFromNow } = useFormatTimeFromNow()
  const updatedTime = Date.parse(updatedAt)
  return (
    <td className="hidden w-43.5 pe-6 align-middle system-xs-regular text-text-tertiary lg:table-cell">
      {Number.isNaN(updatedTime) ? updatedAt : formatTimeFromNow(updatedTime)}
    </td>
  )
}

const DocumentRow = memo(
  ({
    document,
    onRemove,
  }: {
    document: LogicalDocument
    onRemove: (row: HTMLTableRowElement | null) => void
  }) => {
    const rowRef = useRef<HTMLTableRowElement>(null)
    return (
      <tr ref={rowRef} className="h-12 border-t border-divider-subtle">
        <DocumentSelectionCell document={document} />
        <DocumentTitleCell document={document} />
        <DocumentSourceCell documentId={document.id} />
        <DocumentStatusCell documentId={document.id} />
        <DocumentUpdatedCell updatedAt={document.updatedAt} />
        <td className="w-10 align-middle">
          <DocumentActionsMenu document={document} onRemove={() => onRemove(rowRef.current)} />
        </td>
      </tr>
    )
  },
)

export function DocumentsEmpty() {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeDocuments'])
  const canWrite = useAtomValueRawSync(documentCanWriteAtom)
  const uploadAvailable = useAtomValueRawSync(knowledgeFsUploadEnabledAtom)
  const uploadPreviewRestricted = useAtomValueRawSync(documentUploadPreviewRestrictedAtom)
  const { canUpload } = documentUploadAvailability(canWrite, uploadAvailable)

  return (
    <div className="flex min-h-96 flex-1 flex-col items-center justify-center gap-4 overflow-clip p-6 text-center">
      <span className="flex size-12 items-center justify-center rounded-xl bg-background-section text-text-accent">
        <span aria-hidden className="i-ri-file-text-fill size-6" />
      </span>
      <h2 className="text-base leading-[normal] font-semibold text-text-primary">
        {t(($) => $.documentsEmptyTitle)}
      </h2>
      <p className="w-115 max-w-full text-[13px] leading-4 font-normal text-text-tertiary">
        {t(($) => $.documentsEmptyDescription)}
      </p>
      {canUpload && !uploadPreviewRestricted && (
        <p className="system-xs-regular text-text-quaternary">
          {t(($) => $.documentsDropHint, { ns: 'knowledgeDocuments' })}
        </p>
      )}
    </div>
  )
}

export function DocumentsToolbar() {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeDocuments', 'billing'])
  const filter = useAtomValueRawSync(documentFilterAtom)
  const setFilter = useSetAtom(documentFilterAtom)
  const search = useAtomValueRawSync(documentSearchAtom)
  const setSearch = useSetAtom(documentSearchAtom)
  const setMetadataRequest = useSetAtom(documentMetadataAtom)
  const setUploadRequest = useSetAtom(documentUploadAtom)
  const { showTasks } = useAtomValueRawSync(documentsToolbarFactsAtom)
  const canWrite = useAtomValueRawSync(documentCanWriteAtom)
  const uploadAvailable = useAtomValueRawSync(knowledgeFsUploadEnabledAtom)
  const uploading = useAtomValueRawSync(documentUploadingAtom)
  const uploadPreviewRestricted = useAtomValueRawSync(documentUploadPreviewRestrictedAtom)
  const isWorkspaceManager = useAtomValueRawSync(isCurrentWorkspaceManagerAtom)
  const [uploadLimitDialog] = useState(() => createDialogHandle())
  const { canUpload, restrictionReasonId: uploadRestrictionReasonId } = documentUploadAvailability(
    canWrite,
    uploadAvailable,
  )
  const canUpgrade = uploadPreviewRestricted && canManageDowngradeBilling(isWorkspaceManager)
  const addDocumentButton = (
    <Button
      className="gap-1 ps-3"
      variant="primary"
      disabled={!canUpload}
      loading={uploading}
      aria-describedby={!canUpload ? uploadRestrictionReasonId : undefined}
      onClick={uploadPreviewRestricted ? undefined : () => void setUploadRequest('1')}
    >
      <span aria-hidden className="i-ri-add-line size-4" />
      {t(($) => $.addDocument)}
    </Button>
  )

  return (
    <div className="mt-4.5 flex flex-col gap-2 @min-[768px]/knowledge-content:flex-row @min-[768px]/knowledge-content:items-center">
      <Select<DocumentFilter>
        value={filter}
        onValueChange={(value) => {
          if (value) void setFilter(value)
        }}
      >
        <SelectLabel className="sr-only">
          {t(($) => $.documentFilterLabel, { ns: 'knowledgeDocuments' })}
        </SelectLabel>
        <SelectTrigger className="@min-[768px]/knowledge-content:w-35">
          <SelectValue>
            {filter === 'all'
              ? t(($) => $.allDocumentStatuses, { ns: 'knowledgeDocuments' })
              : t(($) => $[`documentStatus.${filter}`])}
          </SelectValue>
          <SelectIcon />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="all">
            <SelectItemText>
              {t(($) => $.allDocumentStatuses, { ns: 'knowledgeDocuments' })}
            </SelectItemText>
            <SelectItemIndicator />
          </SelectItem>
          {(['ready', 'queued', 'processing', 'failed', 'disabled'] as const).map((status) => (
            <SelectItem key={status} value={status}>
              <SelectItemText>{t(($) => $[`documentStatus.${status}`])}</SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <SearchInput
        aria-label={t(($) => $.searchDocuments, { ns: 'knowledgeDocuments' })}
        className="@min-[768px]/knowledge-content:w-60"
        value={search}
        onValueChange={(value) => void setSearch(value)}
        placeholder={t(($) => $.searchDocuments, { ns: 'knowledgeDocuments' })}
      />
      <span className="min-w-0 flex-1" />
      {showTasks && <TaskTrigger />}
      <Button className="gap-1 ps-3" onClick={() => void setMetadataRequest('1')}>
        <span aria-hidden className="i-ri-file-text-line size-4" />
        {t(($) => $.metadata)}
      </Button>
      {uploadPreviewRestricted ? (
        <DialogTrigger
          disabled={!canUpload || uploading}
          handle={uploadLimitDialog}
          render={addDocumentButton}
        />
      ) : (
        addDocumentButton
      )}
      {uploadPreviewRestricted && (
        <PlanLimitDialog
          handle={uploadLimitDialog}
          title={t(($) => $['vectorSpace.documentLimitTitle'], { ns: 'billing' })}
          description={t(
            ($) =>
              $[
                canUpgrade
                  ? 'vectorSpace.documentLimitDescription'
                  : 'planLimit.contactWorkspaceAdmin'
              ],
            { ns: 'billing' },
          )}
          upgradeLabelKey={canUpgrade ? 'upgradeBtn.plan' : null}
        />
      )}
    </div>
  )
}

function DocumentsTableHeader() {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeDocuments'])
  const {
    allSelected,
    canSelect,
    hasSelectableDocuments,
    readOnlyReasonId,
    resultsIncomplete,
    selectionDisabled,
    someSelected,
  } = useAtomValueRawSync(documentTableSelectionFactsAtom)
  const toggleAllFilteredDocuments = useSetAtom(toggleAllFilteredDocumentsAtom)

  return (
    <thead className="system-xs-regular text-text-tertiary">
      <tr>
        <th className="py-2">
          <Checkbox
            className="flex"
            checked={allSelected}
            indeterminate={someSelected && !allSelected}
            disabled={selectionDisabled || !hasSelectableDocuments}
            aria-describedby={
              selectionDisabled && !canSelect
                ? readOnlyReasonId
                : selectionDisabled && resultsIncomplete
                  ? PARTIAL_RESULTS_DESCRIPTION_ID
                  : undefined
            }
            aria-label={t(($) => $.selectAllDocuments, { ns: 'knowledgeDocuments' })}
            onCheckedChange={() => {
              if (!selectionDisabled) toggleAllFilteredDocuments()
            }}
          />
        </th>
        <th className="py-2 pe-6">{t(($) => $.documentColumn)}</th>
        <th className="hidden w-58.5 py-2 pe-6 lg:table-cell">{t(($) => $.sourceColumn)}</th>
        <th className="w-24 py-2 pe-2 sm:w-66 sm:pe-6">{t(($) => $.statusColumn)}</th>
        <th className="hidden w-43.5 py-2 pe-6 lg:table-cell">
          {t(($) => $.updatedColumn, { ns: 'knowledgeDocuments' })}
        </th>
        <th className="w-10 py-2" aria-label={t(($) => $.actionsColumn)} />
      </tr>
    </thead>
  )
}

function DocumentsTable({
  onRemove,
}: {
  onRemove: (documentId: string, row: HTMLTableRowElement | null) => void
}) {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeDocuments'])
  const { t: tCommon } = useTranslation(['common'])
  const {
    documents,
    isPlaceholderData,
    resultsIncomplete,
    sourcesPending,
    documentSnapshotPending,
  } = useAtomValueRawSync(documentTableContentFactsAtom)
  const renderWindowKey = useAtomValueRawSync(documentRenderWindowIdentityAtom)
  const {
    completingResults,
    filterActive,
    hasNextDocumentPage,
    hasNextPage,
    hasRelevantNextSourcePage,
    isFetchingNextDocumentPage,
    isFetchingNextPage,
    isFetchingNextSourcePage,
    isFetchNextPageError,
  } = useAtomValueRawSync(documentListPaginationAtom)
  const fetchNextDocumentPage = useAtomValueRawSync(documentsQueryFetchNextPageAtom)
  const fetchNextSourcePage = useAtomValueRawSync(sourcesQueryFetchNextPageAtom)
  const [renderWindow, setRenderWindow] = useState({
    key: renderWindowKey,
    limit: DOCUMENT_RENDER_BATCH_SIZE,
  })
  if (renderWindow.key !== renderWindowKey)
    setRenderWindow({ key: renderWindowKey, limit: DOCUMENT_RENDER_BATCH_SIZE })
  const visibleDocumentLimit =
    renderWindow.key === renderWindowKey ? renderWindow.limit : DOCUMENT_RENDER_BATCH_SIZE
  const loadMoreButtonRef = useRef<HTMLButtonElement>(null)
  const resultsContainerRef = useRef<HTMLDivElement>(null)
  const restoreLoadMoreFocusRef = useRef(false)
  const visibleDocuments = documents.slice(0, visibleDocumentLimit)
  const hasHiddenDocuments = visibleDocuments.length < documents.length

  useEffect(() => {
    if (isFetchingNextPage || !restoreLoadMoreFocusRef.current) return
    if (hasHiddenDocuments || hasNextPage || isFetchNextPageError) {
      loadMoreButtonRef.current?.focus()
      return
    }
    restoreLoadMoreFocusRef.current = false
    resultsContainerRef.current?.focus()
  }, [hasHiddenDocuments, hasNextPage, isFetchNextPageError, isFetchingNextPage])

  const loadMoreResults = () => {
    const requests: Promise<unknown>[] = []
    if (hasNextDocumentPage && !isFetchingNextDocumentPage) requests.push(fetchNextDocumentPage())
    if (hasRelevantNextSourcePage && !isFetchingNextSourcePage) requests.push(fetchNextSourcePage())
    void Promise.allSettled(requests)
  }

  return (
    <>
      <div
        ref={resultsContainerRef}
        aria-labelledby="new-knowledge-documents-title"
        aria-busy={
          isPlaceholderData ||
          completingResults ||
          isFetchingNextPage ||
          sourcesPending ||
          documentSnapshotPending
        }
        className="mt-3 overflow-x-auto rounded-lg focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
        role="region"
        tabIndex={-1}
      >
        <table className="w-full table-fixed border-collapse lg:table-auto">
          <DocumentsTableHeader />
          <tbody className={cn(isPlaceholderData && 'opacity-60 transition-opacity')}>
            {visibleDocuments.map((document) => (
              <DocumentRow
                key={document.id}
                document={document}
                onRemove={(row) => onRemove(document.id, row)}
              />
            ))}
          </tbody>
        </table>
        {!documents.length &&
          !completingResults &&
          !isFetchNextPageError &&
          !resultsIncomplete &&
          !isPlaceholderData && (
            <p
              aria-live="polite"
              className="py-16 text-center body-sm-regular text-text-tertiary"
              role="status"
            >
              {t(($) => $.noMatchingDocuments, { ns: 'knowledgeDocuments' })}
            </p>
          )}
        {resultsIncomplete && (
          <p
            id={PARTIAL_RESULTS_DESCRIPTION_ID}
            aria-live="polite"
            className={cn(
              'text-center body-sm-regular text-text-tertiary',
              completingResults || isFetchNextPageError
                ? 'sr-only'
                : documents.length
                  ? 'py-4'
                  : 'py-16',
            )}
            role="status"
          >
            {t(($) => $.partialDocumentResults, { ns: 'knowledgeDocuments' })}
          </p>
        )}
        {completingResults && (
          <div className="flex min-h-32 items-center justify-center">
            <LoadingPlaceholder />
          </div>
        )}
      </div>
      {hasHiddenDocuments ? (
        <div className="mt-5 flex justify-center">
          <Button
            ref={loadMoreButtonRef}
            onBlur={() => {
              restoreLoadMoreFocusRef.current = false
            }}
            onClick={() => {
              restoreLoadMoreFocusRef.current = document.activeElement === loadMoreButtonRef.current
              setRenderWindow((current) => ({
                ...current,
                limit: current.limit + DOCUMENT_RENDER_BATCH_SIZE,
              }))
            }}
          >
            {t(($) => $.loadMore)}
          </Button>
        </div>
      ) : isFetchNextPageError ? (
        <div className="mt-5 flex items-center justify-center gap-3" role="alert">
          <span className="system-xs-regular text-text-destructive">
            {t(($) => $.documentsErrorDescription)}
          </span>
          <Button
            ref={loadMoreButtonRef}
            aria-label={`${tCommon(($) => $['operation.retry'])} · ${t(($) => $.documentsErrorDescription)}`}
            loading={isFetchingNextDocumentPage}
            onBlur={(event) => {
              if (event.relatedTarget) restoreLoadMoreFocusRef.current = false
            }}
            onClick={() => {
              restoreLoadMoreFocusRef.current = document.activeElement === loadMoreButtonRef.current
              loadMoreResults()
            }}
          >
            {tCommon(($) => $['operation.retry'])}
          </Button>
        </div>
      ) : hasNextPage && (!filterActive || !completingResults) ? (
        <div className="mt-5 flex justify-center">
          <Button
            ref={loadMoreButtonRef}
            loading={isFetchingNextPage}
            onBlur={(event) => {
              if (event.relatedTarget) restoreLoadMoreFocusRef.current = false
            }}
            onClick={() => {
              restoreLoadMoreFocusRef.current = document.activeElement === loadMoreButtonRef.current
              loadMoreResults()
            }}
          >
            {t(($) => $.loadMore)}
          </Button>
        </div>
      ) : null}
    </>
  )
}

export function DocumentsList({
  onRemove,
}: {
  onRemove: (documentId: string, row: HTMLTableRowElement | null) => void
}) {
  const { t } = useTranslation(['knowledgeDocuments'])

  return (
    <>
      <div className="min-w-0">
        <DocumentsTable onRemove={onRemove} />
      </div>
      <p className="flex min-h-4 items-center gap-1.5 system-xs-regular text-text-tertiary">
        <span aria-hidden className="i-ri-information-2-line size-3.5" />
        {t(($) => $.lastReadyRevisionHint, { ns: 'knowledgeDocuments' })}
      </p>
      <DocumentPermissionRecoveryBulkRegion>
        <DocumentBulkActionsToolbar />
      </DocumentPermissionRecoveryBulkRegion>
    </>
  )
}

export function DocumentDropOverlay({ fileSizeLimitMb }: { fileSizeLimitMb: number }) {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeDocuments'])

  return (
    <div
      className="pointer-events-none absolute inset-0 z-30 flex flex-col items-center justify-center rounded-lg border-2 border-dashed border-divider-regular bg-[rgba(255,255,255,0.5)] text-center backdrop-blur-[5px]"
      role="status"
    >
      <div className="flex h-22 w-57 items-center justify-center gap-2 rounded-xl border border-dashed border-divider-regular bg-components-panel-bg shadow-xs">
        <span aria-hidden className="i-ri-file-word-2-fill size-6 text-text-accent" />
        <span aria-hidden className="i-ri-file-pdf-2-fill size-6 text-text-destructive" />
        <span aria-hidden className="i-ri-file-excel-fill size-6 text-text-success" />
        <span aria-hidden className="i-ri-file-text-fill size-6 text-text-tertiary" />
      </div>
      <p className="mt-4 system-md-semibold text-text-primary">
        {t(($) => $.dropFilesHere, { ns: 'knowledgeDocuments' })}
      </p>
      <p className="mt-1 system-xs-regular text-text-tertiary">
        {t(($) => $.documentUploadFormats, { size: fileSizeLimitMb })}
      </p>
    </div>
  )
}
