'use client'

import type { DocumentWithSegmentsResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { DocumentToRename } from './rename-document-form'
import type { SortType } from '@/service/datasets'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { CheckboxGroup } from '@langgenius/dify-ui/checkbox-group'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle, Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { Pagination } from '@langgenius/dify-ui/pagination'
import { useQueryClient, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import EditMetadataBatchModal from '@/app/components/datasets/metadata/edit-metadata-batch/modal'
import useBatchEditDocumentMetadata from '@/app/components/datasets/metadata/hooks/use-batch-edit-document-metadata'
import { useDatasetDetailContextWithSelector as useDatasetDetailContext } from '@/context/dataset-detail'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { ChunkingMode, DocumentActionType } from '@/models/datasets'
import { documentRenameFilter } from '@/service/datasets'
import { getDatasetACLCapabilities } from '@/utils/permission'
import BatchAction from '../detail/completed/common/batch-action'
import DocumentTableRow from './document-list/components/document-table-row'
import SortHeader from './document-list/components/sort-header'
import { useDocumentActions } from './document-list/hooks/use-document-actions'
import { useDocumentSelection } from './document-list/hooks/use-document-selection'
import { useDocumentSort } from './document-list/hooks/use-document-sort'
import { RenameDocumentForm } from './rename-document-form'

type LocalDoc = DocumentWithSegmentsResponse & { percent?: number }

type PaginationProps = {
  className?: string
  current: number
  total: number
  limit?: number
  onChange: (page: number) => void
  onLimitChange?: (limit: number) => void
}

type DocumentListProps = {
  embeddingAvailable: boolean
  documents: LocalDoc[]
  selectedIds: string[]
  onSelectedIdChange: (selectedIds: string[]) => void
  datasetId: string
  isPlaceholderData?: boolean
  pagination: PaginationProps
  onDelete: (id: string, row: HTMLTableRowElement | null) => void
  onUpdate: (operationName?: string) => void
  onManageMetadata: () => void
  remoteSortValue: string
  onSortChange: (value: SortType) => void
}

/**
 * Document list component including basic information
 */
const DocumentList = ({
  embeddingAvailable,
  documents = [],
  selectedIds,
  onSelectedIdChange,
  datasetId,
  isPlaceholderData,
  pagination,
  onUpdate,
  onDelete,
  onManageMetadata,
  remoteSortValue,
  onSortChange,
}: DocumentListProps) => {
  const { t } = useTranslation(['common', 'datasetDocuments', 'dataset', 'knowledgeSpace'])
  const pageSize = pagination.limit ?? 10
  const totalPages = Math.max(Math.ceil(pagination.total / pageSize), 1)
  const datasetConfig = useDatasetDetailContext((s) => s.dataset)
  const { data: currentUserId } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const datasetACLCapabilities = useMemo(
    () =>
      getDatasetACLCapabilities(datasetConfig?.permission_keys, {
        currentUserId,
        resourceMaintainer: datasetConfig?.maintainer,
        workspacePermissionKeys,
      }),
    [
      datasetConfig?.maintainer,
      datasetConfig?.permission_keys,
      currentUserId,
      workspacePermissionKeys,
    ],
  )
  const chunkingMode = datasetConfig?.doc_form
  const isGeneralMode = chunkingMode !== ChunkingMode.parentChild
  const isQAMode = chunkingMode === ChunkingMode.qa

  // Sorting
  const { sortField, sortOrder, handleSort } = useDocumentSort({
    remoteSortValue,
    onRemoteSortChange: onSortChange,
  })

  // Selection
  const { hasErrorDocumentsSelected, downloadableSelectedIds, clearSelection } =
    useDocumentSelection({
      documents,
      selectedIds,
      onSelectedIdChange,
    })
  const documentIds = useMemo(() => documents.map((doc) => doc.id), [documents])

  // Actions
  const { handleAction, handleBatchReIndex, handleBatchDownload } = useDocumentActions({
    datasetId,
    selectedIds,
    downloadableSelectedIds,
    onUpdate,
    onClearSelection: clearSelection,
  })

  // Batch edit metadata
  const { isShowEditModal, showEditModal, hideEditModal, originalList, handleSave } =
    useBatchEditDocumentMetadata({
      datasetId,
      docList: documents.filter((doc) => selectedIds.includes(doc.id)),
      selectedDocumentIds: selectedIds,
      onUpdate,
    })

  const [renameDialog] = useState(() => createDialogHandle<DocumentToRename>())
  const queryClient = useQueryClient()
  const activeDocumentIdRef = useRef<string>(null)
  return (
    <div className="relative mt-3 flex size-full flex-col">
      <div role="status" aria-atomic="true" className="sr-only">
        {t(($) => $.documentsSelected, {
          ns: 'knowledgeSpace',
          count: selectedIds.length,
        })}
      </div>
      <CheckboxGroup
        value={selectedIds}
        onValueChange={(nextSelectedIds) => onSelectedIdChange(nextSelectedIds)}
        allValues={documentIds}
        className="relative h-0 grow overflow-x-auto"
      >
        <table className="w-full max-w-full min-w-175 border-collapse border-0 text-sm">
          <thead className="h-8 border-b border-divider-subtle text-xs/8 font-medium text-text-tertiary uppercase">
            <tr className="[&>th]:box-border [&>th]:max-w-50 [&>th]:py-0 [&>th]:ps-3 [&>th]:pe-2.5">
              <th className="w-12">
                <div className="flex items-center gap-2">
                  {embeddingAvailable && (
                    <Checkbox
                      className="shrink-0"
                      parent
                      aria-label={t(($) => $['operation.selectAll'], { ns: 'common' })}
                    />
                  )}
                  #
                </div>
              </th>
              <th>{t(($) => $['list.table.header.fileName'], { ns: 'datasetDocuments' })}</th>
              <th className="w-32.5">
                {t(($) => $['list.table.header.chunkingMode'], { ns: 'datasetDocuments' })}
              </th>
              <th className="w-24">
                {t(($) => $['list.table.header.words'], { ns: 'datasetDocuments' })}
              </th>
              <th
                className="w-44"
                aria-sort={
                  sortField === 'hit_count'
                    ? sortOrder === 'asc'
                      ? 'ascending'
                      : 'descending'
                    : undefined
                }
              >
                <SortHeader
                  field="hit_count"
                  label={t(($) => $['list.table.header.hitCount'], { ns: 'datasetDocuments' })}
                  currentSortField={sortField}
                  sortOrder={sortOrder}
                  onSort={handleSort}
                />
              </th>
              <th
                className="w-44"
                aria-sort={
                  sortField === 'created_at'
                    ? sortOrder === 'asc'
                      ? 'ascending'
                      : 'descending'
                    : undefined
                }
              >
                <SortHeader
                  field="created_at"
                  label={t(($) => $['list.table.header.uploadTime'], { ns: 'datasetDocuments' })}
                  currentSortField={sortField}
                  sortOrder={sortOrder}
                  onSort={handleSort}
                />
              </th>
              <th className="w-40">
                {t(($) => $['list.table.header.status'], { ns: 'datasetDocuments' })}
              </th>
              <th className="w-20">
                {t(($) => $['list.table.header.action'], { ns: 'datasetDocuments' })}
              </th>
            </tr>
          </thead>
          <tbody
            aria-busy={isPlaceholderData || undefined}
            className={cn(
              'text-text-secondary [&>tr>td]:box-border [&>tr>td]:max-w-50 [&>tr>td]:py-1.25 [&>tr>td]:ps-3 [&>tr>td]:pe-2.5',
              isPlaceholderData && 'opacity-60 transition-opacity',
            )}
          >
            {documents.map((doc, index) => (
              <DocumentTableRow
                key={doc.id}
                doc={doc}
                index={index}
                datasetId={datasetId}
                isGeneralMode={isGeneralMode}
                isQAMode={isQAMode}
                embeddingAvailable={embeddingAvailable}
                renameDialog={renameDialog}
                onUpdate={onUpdate}
                onDelete={(row) => onDelete(doc.id, row)}
              />
            ))}
          </tbody>
        </table>
      </CheckboxGroup>

      {selectedIds.length > 0 && (
        <BatchAction
          className="absolute inset-s-0 bottom-16 z-20"
          selectedIds={selectedIds}
          onArchive={
            datasetACLCapabilities.canEdit ? handleAction(DocumentActionType.archive) : undefined
          }
          onBatchSummary={
            datasetACLCapabilities.canEdit ? handleAction(DocumentActionType.summary) : undefined
          }
          onBatchEnable={
            datasetACLCapabilities.canEdit ? handleAction(DocumentActionType.enable) : undefined
          }
          onBatchDisable={
            datasetACLCapabilities.canEdit ? handleAction(DocumentActionType.disable) : undefined
          }
          onBatchDownload={
            datasetACLCapabilities.canDocumentDownload && downloadableSelectedIds.length > 0
              ? handleBatchDownload
              : undefined
          }
          onBatchDelete={
            datasetACLCapabilities.canDeleteFile
              ? handleAction(DocumentActionType.delete)
              : undefined
          }
          onEditMetadata={datasetACLCapabilities.canEdit ? showEditModal : undefined}
          onBatchReIndex={
            datasetACLCapabilities.canEdit && hasErrorDocumentsSelected
              ? handleBatchReIndex
              : undefined
          }
          onCancel={clearSelection}
        />
      )}

      {!!pagination.total && (
        <Pagination
          className="shrink-0"
          page={pagination.current + 1}
          totalPages={totalPages}
          onPageChange={(page) => pagination.onChange(page - 1)}
          labels={{
            previous: t(($) => $['pagination.previous'], { ns: 'common' }),
            next: t(($) => $['pagination.next'], { ns: 'common' }),
            editPageNumber: (page, totalPages) =>
              t(($) => $['pagination.editPageNumber'], { ns: 'common', page, totalPages }),
            pageNumberInput: t(($) => $['pagination.pageNumber'], { ns: 'common' }),
          }}
          pageSize={
            pagination.onLimitChange
              ? {
                  value: pageSize,
                  options: [10, 25, 50],
                  onValueChange: pagination.onLimitChange,
                  label: t(($) => $['pagination.perPage'], { ns: 'common' }),
                  ariaLabel: t(($) => $['pagination.perPage'], { ns: 'common' }),
                }
              : undefined
          }
        />
      )}

      <Dialog
        handle={renameDialog}
        onOpenChange={(open, details) => {
          if (
            !open &&
            details.reason !== 'imperative-action' &&
            activeDocumentIdRef.current &&
            queryClient.isMutating(documentRenameFilter(datasetId, activeDocumentIdRef.current))
          )
            details.cancel()
        }}
      >
        {({ payload }) => (
          <DialogContent>
            {payload && (
              <RenameDocumentForm
                activeDocumentIdRef={activeDocumentIdRef}
                datasetId={datasetId}
                document={payload}
                onRenamed={() => renameDialog.close()}
              />
            )}
          </DialogContent>
        )}
      </Dialog>

      {isShowEditModal && (
        <EditMetadataBatchModal
          datasetId={datasetId}
          documentNum={selectedIds.length}
          list={originalList}
          onSave={handleSave}
          onHide={hideEditModal}
          onShowManage={() => {
            hideEditModal()
            onManageMetadata()
          }}
        />
      )}
    </div>
  )
}

export default DocumentList
