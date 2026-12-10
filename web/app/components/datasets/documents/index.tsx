'use client'

import type { ComponentProps } from 'react'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { useMutation, useQuery, useQueryClient, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useCallback, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { toCreationDataSourceType } from '@/app/components/datasets/dataset-fields'
import { useDatasetDetailContextWithSelector } from '@/context/dataset-detail'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { DataSourceType } from '@/models/datasets'
import { useRouter } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { getAdjacentFocusTargets } from '@/utils/get-adjacent-focus-targets'
import { getDatasetACLCapabilities } from '@/utils/permission'
import useEditDocumentMetadata from '../metadata/hooks/use-edit-dataset-metadata'
import DocumentsHeader from './components/documents-header'
import EmptyElement from './components/empty-element'
import List from './components/list'
import { useDocumentsPageState } from './hooks/use-documents-page-state'
import { toDocumentListQuery } from './status-filter'

type IDocumentsProps = {
  datasetId: string
}

const POLLING_INTERVAL = 2500
const TERMINAL_INDEXING_STATUSES = new Set(['completed', 'paused', 'error'])
const FORCED_POLLING_STATUSES = new Set(['queuing', 'indexing', 'paused'])

type ListProps = ComponentProps<typeof List>

type DocumentsContentProps = {
  isListLoading: boolean
  hasDocumentsRes: boolean
  isPlaceholderData: boolean
  total: number
  documents: ListProps['documents']
  embeddingAvailable: boolean
  datasetId: string
  selectedIds: string[]
  onSelectedIdChange: (selectedIds: string[]) => void
  remoteSortValue: ListProps['remoteSortValue']
  onSortChange: ListProps['onSortChange']
  currPage: number
  limit: number
  onLimitChange: ListProps['pagination']['onLimitChange']
  onPageChange: ListProps['pagination']['onChange']
  onUpdate: ListProps['onUpdate']
  onDelete: ListProps['onDelete']
  onManageMetadata: ListProps['onManageMetadata']
  canAdd: boolean
  emptyType: 'upload' | 'sync'
  onAddDocument: () => void
}

const DocumentsContent = ({
  isListLoading,
  hasDocumentsRes,
  isPlaceholderData,
  total,
  documents,
  embeddingAvailable,
  datasetId,
  selectedIds,
  onSelectedIdChange,
  remoteSortValue,
  onSortChange,
  currPage,
  limit,
  onLimitChange,
  onPageChange,
  onUpdate,
  onDelete,
  onManageMetadata,
  canAdd,
  emptyType,
  onAddDocument,
}: DocumentsContentProps) => {
  // An empty result kept from the previous filter says nothing about the next one.
  if ((isListLoading && !hasDocumentsRes) || (isPlaceholderData && total === 0))
    return <LoadingPlaceholder className="h-full" />

  if (total > 0) {
    return (
      <List
        embeddingAvailable={embeddingAvailable}
        documents={documents}
        datasetId={datasetId}
        isPlaceholderData={isPlaceholderData}
        onUpdate={onUpdate}
        onDelete={onDelete}
        selectedIds={selectedIds}
        onSelectedIdChange={onSelectedIdChange}
        remoteSortValue={remoteSortValue}
        onSortChange={onSortChange}
        pagination={{
          total,
          limit,
          onLimitChange,
          current: currPage,
          onChange: onPageChange,
        }}
        onManageMetadata={onManageMetadata}
      />
    )
  }

  return <EmptyElement canAdd={canAdd} onClick={onAddDocument} type={emptyType} />
}

const Documents = ({ datasetId }: IDocumentsProps) => {
  const { t } = useTranslation(['common', 'datasetDocuments'])
  const describeRequestError = useRequestErrorDescriber()
  const listRef = useRef<HTMLDivElement>(null)
  const [deleteDialog] = useState(() =>
    createAlertDialogHandle<{
      id: string
      adjacentFocusTargets: HTMLElement[]
      fallbackFocus: { current: HTMLElement | null }
    }>(),
  )
  const deletion = useMutation(
    consoleQuery.datasets.byDatasetId.documents.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const router = useRouter()

  const dataset = useDatasetDetailContextWithSelector((s) => s.dataset)
  const { data: currentUserId } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const embeddingAvailable = !!dataset?.embedding_available
  const datasetACLCapabilities = getDatasetACLCapabilities(dataset?.permission_keys, {
    currentUserId,
    resourceMaintainer: dataset?.maintainer,
    workspacePermissionKeys,
  })

  // Use custom hook for page state management
  const {
    inputValue,
    debouncedSearchValue,
    handleInputChange,
    statusFilterValue,
    sortValue,
    normalizedStatusFilterValue,
    handleStatusFilterChange,
    handleStatusFilterClear,
    handleSortChange,
    currPage,
    limit,
    handlePageChange,
    handleLimitChange,
    selectedIds,
    setSelectedIds,
  } = useDocumentsPageState()

  // Fetch document list
  const {
    data: documentsRes,
    isLoading: isListLoading,
    isPlaceholderData,
  } = useQuery(
    consoleQuery.datasets.byDatasetId.documents.get.queryOptions({
      input: {
        params: { dataset_id: datasetId },
        query: toDocumentListQuery({
          page: currPage + 1,
          limit,
          keyword: debouncedSearchValue,
          status: normalizedStatusFilterValue,
          sort: sortValue,
        }),
      },
      placeholderData: keepPreviousDataForKey(
        consoleQuery.datasets.byDatasetId.documents.get.key({
          input: { params: { dataset_id: datasetId } },
          type: 'query',
        }),
      ),
      refetchInterval: (query) => {
        const shouldForcePolling =
          normalizedStatusFilterValue !== 'all' &&
          FORCED_POLLING_STATUSES.has(normalizedStatusFilterValue)
        const documents = query.state.data?.data
        if (!documents) return POLLING_INTERVAL
        const hasIncompleteDocuments = documents.some(
          ({ indexing_status }) => !TERMINAL_INDEXING_STATUSES.has(indexing_status ?? ''),
        )
        return shouldForcePolling || hasIncompleteDocuments ? POLLING_INTERVAL : false
      },
    }),
  )

  // Invalidation hooks
  const queryClient = useQueryClient()
  const invalidDocumentList = useCallback(
    () =>
      invalidateQueryKeys(queryClient, [
        consoleQuery.datasets.byDatasetId.documents.get.key({
          input: { params: { dataset_id: datasetId } },
        }),
      ]),
    [queryClient, datasetId],
  )

  const handleUpdate = useCallback(
    (operationName?: string) => {
      // Syncs run through read endpoints, which the invalidation fallback skips.
      if (operationName === 'sync') {
        void invalidateQueryKeys(queryClient, [
          consoleQuery.datasets.byDatasetId.documents.get.key({
            input: { params: { dataset_id: datasetId } },
          }),
          consoleQuery.datasets.byDatasetId.documents.byDocumentId.get.key(),
        ])
      }
      setTimeout(() => {
        const params = { dataset_id: datasetId }
        void invalidateQueryKeys(queryClient, [
          consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.get.key({
            input: { params },
          }),
          consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.bySegmentId.childChunks.get.key(
            { input: { params } },
          ),
        ])
      }, 5000)
    },
    [queryClient, datasetId],
  )

  // Metadata editing hook
  const {
    isShowEditModal: isShowEditMetadataModal,
    showEditModal: showEditMetadataModal,
    hideEditModal: hideEditMetadataModal,
    datasetMetaData,
    handleAddMetaData,
    handleRename,
    handleDeleteMetaData,
    builtInEnabled,
    setBuiltInEnabled,
    builtInMetaData,
  } = useEditDocumentMetadata({
    datasetId,
    dataset,
    onUpdateDocList: invalidDocumentList,
  })

  // Route to document creation page
  const routeToDocCreate = useCallback(() => {
    if (!datasetACLCapabilities.canUse) return
    if (dataset?.runtime_mode === 'rag_pipeline') {
      router.push(`/datasets/${datasetId}/documents/create-from-pipeline`)
      return
    }
    router.push(`/datasets/${datasetId}/documents/create`)
  }, [dataset?.runtime_mode, datasetACLCapabilities.canUse, datasetId, router])

  const total = documentsRes?.total || 0
  const documentsList = documentsRes?.data

  const handleDeleteDocument = useCallback(
    (id: string, row: HTMLTableRowElement | null) => {
      const adjacentFocusTargets = getAdjacentFocusTargets(row, (sibling) =>
        sibling.querySelector<HTMLAnchorElement>('a[href]'),
      )
      deleteDialog.openWithPayload({
        id,
        adjacentFocusTargets,
        fallbackFocus: { current: null },
      })
    },
    [deleteDialog],
  )

  return (
    <div className="flex h-full flex-col">
      <DocumentsHeader
        datasetId={datasetId}
        dataSourceType={toCreationDataSourceType(dataset?.data_source_type)}
        embeddingAvailable={embeddingAvailable}
        canManageMetadata={datasetACLCapabilities.canEdit}
        canAddDocument={datasetACLCapabilities.canUse}
        canEditDocument={datasetACLCapabilities.canEdit}
        statusFilterValue={statusFilterValue}
        sortValue={sortValue}
        inputValue={inputValue}
        onStatusFilterChange={handleStatusFilterChange}
        onStatusFilterClear={handleStatusFilterClear}
        onSortChange={handleSortChange}
        onInputChange={handleInputChange}
        isShowEditMetadataModal={isShowEditMetadataModal}
        showEditMetadataModal={showEditMetadataModal}
        hideEditMetadataModal={hideEditMetadataModal}
        datasetMetaData={datasetMetaData}
        builtInMetaData={builtInMetaData}
        builtInEnabled={!!builtInEnabled}
        onAddMetaData={handleAddMetaData}
        onRenameMetaData={handleRename}
        onDeleteMetaData={handleDeleteMetaData}
        onBuiltInEnabledChange={setBuiltInEnabled}
        onAddDocument={routeToDocCreate}
      />
      <div
        ref={listRef}
        tabIndex={-1}
        role="region"
        aria-label={t(($) => $['list.title'], { ns: 'datasetDocuments' })}
        className="flex h-0 grow flex-col px-6 pt-4 focus-visible:outline-2 focus-visible:outline-state-accent-solid"
      >
        <DocumentsContent
          isListLoading={isListLoading}
          hasDocumentsRes={!!documentsRes}
          isPlaceholderData={isPlaceholderData}
          total={total}
          documents={documentsList || []}
          embeddingAvailable={embeddingAvailable}
          datasetId={datasetId}
          selectedIds={selectedIds}
          onSelectedIdChange={setSelectedIds}
          remoteSortValue={sortValue}
          onSortChange={handleSortChange}
          currPage={currPage}
          limit={limit}
          onLimitChange={handleLimitChange}
          onPageChange={handlePageChange}
          onUpdate={handleUpdate}
          onDelete={handleDeleteDocument}
          onManageMetadata={showEditMetadataModal}
          canAdd={embeddingAvailable && datasetACLCapabilities.canUse}
          emptyType={dataset?.data_source_type === DataSourceType.NOTION ? 'sync' : 'upload'}
          onAddDocument={routeToDocCreate}
        />
      </div>
      <AlertDialog
        handle={deleteDialog}
        onOpenChange={(open, details) => {
          if (!open && deletion.isPending && details.reason !== 'imperative-action')
            details.cancel()
        }}
        onOpenChangeComplete={(open) => {
          if (!open) deletion.reset()
        }}
      >
        {({ payload }) => (
          <AlertDialogContent
            finalFocus={() => {
              const fallback = payload?.fallbackFocus.current
              if (!fallback) return true
              const target =
                payload.adjacentFocusTargets.find((element) => element.isConnected) ?? fallback
              target.focus({ preventScroll: true })
              return false
            }}
          >
            <AlertDialogHeader>
              <AlertDialogTitle>
                {t(($) => $['list.delete.title'], { ns: 'datasetDocuments' })}
              </AlertDialogTitle>
              <AlertDialogDescription>
                {t(($) => $['list.delete.content'], { ns: 'datasetDocuments' })}
              </AlertDialogDescription>
              {deletion.isError && (
                <p role="alert" className="text-text-destructive">
                  {describeRequestError(
                    deletion.error,
                    t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
                  )}
                </p>
              )}
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancelButton disabled={deletion.isPending}>
                {t(($) => $['operation.cancel'], { ns: 'common' })}
              </AlertDialogCancelButton>
              <AlertDialogConfirmButton
                loading={deletion.isPending}
                onClick={() => {
                  if (!payload || deletion.isPending) return
                  deletion.mutate(
                    { params: { dataset_id: datasetId }, query: { document_id: [payload.id] } },
                    {
                      onSuccess: () => {
                        setSelectedIds(selectedIds.filter((id) => id !== payload.id))
                        payload.fallbackFocus.current = listRef.current
                        deleteDialog.close()
                      },
                    },
                  )
                }}
              >
                {t(($) => $['operation.sure'], { ns: 'common' })}
              </AlertDialogConfirmButton>
            </AlertDialogFooter>
          </AlertDialogContent>
        )}
      </AlertDialog>
    </div>
  )
}

export default Documents
