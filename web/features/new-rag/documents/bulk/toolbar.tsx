'use client'

import type { AlertDialogActions } from '@langgenius/dify-ui/alert-dialog'
import type { DialogActions } from '@langgenius/dify-ui/dialog'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { useAtomValueRawSync, useSetAtom } from 'jotai'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { ReindexConfirmDialogContent } from '../reindex-confirm-dialog'
import { documentBulkPendingActionAtom } from '../state/bulk'
import { reindexUnavailabilityAtom } from '../state/results'
import { documentCanDownloadAtom, documentCanWriteAtom } from '../state/runtime'
import {
  clearDocumentSelectionAtom,
  documentSelectionLimitExceededAtom,
  downloadableDocumentIdsAtom,
  MAX_SELECTED_DOCUMENTS,
  selectedDocumentResultsUnavailableAtom,
  selectionAvailabilityActionVisibleAtom,
  selectionAvailabilityDisabledAtom,
  selectionAvailabilityTargetEnabledAtom,
  selectionReindexDisabledAtom,
  validSelectedDocumentIdsAtom,
} from '../state/selection'
import { useReindexConfirmation } from '../use-reindex-confirmation'
import {
  useBulkAvailabilityAction,
  useBulkDownloadAction,
  useBulkReindexAction,
  useBulkRemoveAction,
} from './use-bulk-actions'

const selectionLimitId = 'document-selection-limit'

function BulkReindexAction() {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeDocuments'])
  const { t: tCommon } = useTranslation(['common'])
  const disabled = useAtomValueRawSync(selectedDocumentResultsUnavailableAtom)
  const reindexDisabled = useAtomValueRawSync(selectionReindexDisabledAtom)
  const unavailableReason = useAtomValueRawSync(reindexUnavailabilityAtom)
  const selectionLimitExceeded = useAtomValueRawSync(documentSelectionLimitExceededAtom)
  const selectedCount = useAtomValueRawSync(validSelectedDocumentIdsAtom).size
  const { busy, pending, run } = useBulkReindexAction()
  const unavailable = disabled || reindexDisabled || busy
  // The selection can change behind the dialog; what is confirmed is the selection as it is then.
  const confirmation = useReindexConfirmation(!unavailable)
  const reindexActionsRef = useRef<DialogActions>(null)
  const disabledReason =
    unavailableReason === 'sources'
      ? t(($) => $.sourcesErrorDescription)
      : unavailableReason === 'documents'
        ? t(($) => $.documentsErrorDescription)
        : unavailableReason === 'loading'
          ? tCommon(($) => $.loading)
          : unavailableReason === 'partial'
            ? t(($) => $.partialDocumentResults, { ns: 'knowledgeDocuments' })
            : undefined

  return (
    <>
      <Button
        aria-describedby={
          disabled
            ? 'document-reindex-unavailable'
            : selectionLimitExceeded
              ? selectionLimitId
              : undefined
        }
        className="shrink-0"
        disabled={disabled || reindexDisabled || (busy && !pending)}
        loading={pending}
        size="sm"
        onClick={() => confirmation.setOpen(true)}
      >
        {t(($) => $.reindexDocuments)}
      </Button>
      <Dialog
        actionsRef={reindexActionsRef}
        open={confirmation.open}
        onOpenChange={confirmation.setOpen}
      >
        <DialogContent>
          <ReindexConfirmDialogContent
            confirmLabel={t(($) => $.reindexDocuments)}
            scope={t(($) => $.documentsSelected, { count: selectedCount })}
            onConfirm={() => {
              reindexActionsRef.current?.close()
              void run()
            }}
          />
        </DialogContent>
      </Dialog>
      {disabled && disabledReason && (
        <span
          id="document-reindex-unavailable"
          className="max-w-44 shrink-0 system-2xs-regular text-text-tertiary"
          role="status"
        >
          {t(($) => $.reindexDocuments)}
          {' · '}
          {disabledReason}
        </span>
      )}
    </>
  )
}

function BulkDownloadAction() {
  const { t } = useTranslation(['knowledgeDocuments'])
  const canDownload = useAtomValueRawSync(documentCanDownloadAtom)
  const downloadableDocumentIds = useAtomValueRawSync(downloadableDocumentIdsAtom)
  const disabled = !canDownload || !downloadableDocumentIds.length
  const { busy, pending, run } = useBulkDownloadAction()

  return (
    <>
      <Button
        aria-describedby={disabled ? 'document-download-unavailable' : undefined}
        className="shrink-0"
        disabled={disabled || (busy && !pending)}
        loading={pending}
        size="sm"
        onClick={() => void run()}
      >
        {t(($) => $.downloadDocuments, { ns: 'knowledgeDocuments' })}
      </Button>
      <span id="document-download-unavailable" className="sr-only">
        {t(($) => $.documentActionsUnavailable, { ns: 'knowledgeDocuments' })}
      </span>
    </>
  )
}

function BulkAvailabilityAction() {
  const { t } = useTranslation(['knowledgeSpace'])
  const { t: tDataset } = useTranslation(['dataset'])
  const actionVisible = useAtomValueRawSync(selectionAvailabilityActionVisibleAtom)
  const actionDisabled = useAtomValueRawSync(selectionAvailabilityDisabledAtom)
  const targetEnabled = useAtomValueRawSync(selectionAvailabilityTargetEnabledAtom)
  const resultsUnavailable = useAtomValueRawSync(selectedDocumentResultsUnavailableAtom)
  const { busy, pending, run } = useBulkAvailabilityAction()

  if (!actionVisible) return null

  return (
    <Button
      className="shrink-0"
      disabled={resultsUnavailable || actionDisabled || (busy && !pending)}
      size="sm"
      loading={pending}
      onClick={() => void run()}
    >
      {targetEnabled ? tDataset(($) => $.enable) : t(($) => $.disableSource)}
    </Button>
  )
}

function BulkRemoveAction() {
  const { t: tCommon } = useTranslation(['common'])
  const actionsRef = useRef<AlertDialogActions>(null)
  const resultsUnavailable = useAtomValueRawSync(selectedDocumentResultsUnavailableAtom)
  const selectionLimitExceeded = useAtomValueRawSync(documentSelectionLimitExceededAtom)
  const { busy, pending, run } = useBulkRemoveAction()

  return (
    <AlertDialog
      actionsRef={actionsRef}
      onOpenChange={(open, details) => {
        if (!open && details.reason !== 'imperative-action' && pending) details.cancel()
      }}
    >
      <AlertDialogTrigger
        render={
          <Button
            aria-describedby={selectionLimitExceeded ? selectionLimitId : undefined}
            className="shrink-0"
            disabled={resultsUnavailable || selectionLimitExceeded || (busy && !pending)}
            loading={pending}
            size="sm"
            tone="destructive"
            variant="secondary"
          >
            {tCommon(($) => $['operation.remove'])}
          </Button>
        }
      />
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{tCommon(($) => $['operation.deleteConfirmTitle'])}</AlertDialogTitle>
          <AlertDialogDescription>
            {tCommon(($) => $['operation.confirmAction'])}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancelButton disabled={pending}>
            {tCommon(($) => $['operation.cancel'])}
          </AlertDialogCancelButton>
          <AlertDialogConfirmButton
            loading={pending}
            tone="destructive"
            onClick={() =>
              void run().then((removed) => {
                if (removed) actionsRef.current?.close()
              })
            }
          >
            {tCommon(($) => $['operation.remove'])}
          </AlertDialogConfirmButton>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

export function DocumentBulkActionsToolbar() {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeDocuments'])
  const canDownload = useAtomValueRawSync(documentCanDownloadAtom)
  const canWrite = useAtomValueRawSync(documentCanWriteAtom)
  const selectedDocumentIds = useAtomValueRawSync(validSelectedDocumentIdsAtom)
  const selectionLimitExceeded = useAtomValueRawSync(documentSelectionLimitExceededAtom)
  const clearSelectedDocuments = useSetAtom(clearDocumentSelectionAtom)
  const busy = Boolean(useAtomValueRawSync(documentBulkPendingActionAtom))

  if ((!canWrite && !canDownload) || !selectedDocumentIds.size) return null

  return (
    <div className="pointer-events-none fixed inset-s-0 inset-e-0 bottom-[calc(1.75rem+env(safe-area-inset-bottom,0px))] z-20 flex justify-center ps-[calc(1rem+env(safe-area-inset-left,0px))] pe-[calc(1rem+env(safe-area-inset-right,0px))] sm:inset-s-(--new-rag-sidebar-width,0px)">
      <div
        aria-label={t(($) => $.bulkDocumentActions, { ns: 'knowledgeDocuments' })}
        className="pointer-events-auto flex max-w-full min-w-0 items-center gap-2 overflow-x-auto rounded-[14px] border border-divider-subtle bg-components-panel-bg py-2.5 ps-4 pe-2.5 shadow-[0_12px_32px_-6px_rgba(15,23,41,0.16),0_2px_6px_rgba(15,23,41,0.06)]"
        role="group"
      >
        <span className="shrink-0 text-[13px] leading-4.5 font-medium text-text-primary">
          {t(($) => $.documentsSelected, {
            count: selectedDocumentIds.size,
          })}
        </span>
        {canWrite && selectionLimitExceeded && (
          <span
            id={selectionLimitId}
            className="max-w-44 shrink-0 system-2xs-regular text-text-warning"
            role="status"
          >
            {t(($) => $.documentSelectionLimit, {
              max: MAX_SELECTED_DOCUMENTS,
              ns: 'knowledgeDocuments',
            })}
          </span>
        )}
        <span aria-hidden className="h-5 w-px shrink-0 bg-divider-regular" />
        {canWrite && <BulkReindexAction />}
        {canDownload && <BulkDownloadAction />}
        {canWrite && <BulkAvailabilityAction />}
        {canWrite && <BulkRemoveAction />}
        <Button
          variant="ghost"
          size="sm"
          aria-label={t(($) => $.clearDocumentSelection, { ns: 'knowledgeDocuments' })}
          className="size-6.5 shrink-0 px-0"
          disabled={busy}
          onClick={() => {
            document.getElementById('new-knowledge-documents-title')?.focus()
            clearSelectedDocuments()
          }}
        >
          <span aria-hidden className="i-ri-close-line size-3.5" />
        </Button>
      </div>
    </div>
  )
}
