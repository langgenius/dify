'use client'

import type {
  DocumentDetailResponse,
  SegmentBatchImportStatusResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import type { FileItem } from '@/models/datasets'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { cn } from '@langgenius/dify-ui/cn'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import { Separator } from '@langgenius/dify-ui/separator'
import {
  Sheet,
  SheetBody,
  SheetContent,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
} from '@langgenius/dify-ui/sheet'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useMutation, useQuery, useQueryClient, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { documentRenameFilter } from '@/app/components/datasets/documents/document-rename-filter'
import Metadata from '@/app/components/datasets/metadata/metadata-document'
import { toast } from '@/app/notifications'
import { useDatasetDetailContextWithSelector } from '@/context/dataset-detail'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { ContextSelectorProvider } from '@/context/selector-provider'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import useDocumentTitle from '@/hooks/use-document-title'
import { ChunkingMode, DisplayStatusList, isDocumentDisplayStatus } from '@/models/datasets'
import { useRouter, useSearchParams } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { isSegmentImportStatus, segmentImportStatus } from '@/types/dataset'
import { getErrorMessage } from '@/utils/error-message'
import { getDatasetACLCapabilities } from '@/utils/permission'
import Operations from '../components/operations'
import { RenameDocumentForm } from '../components/rename-document-form'
import StatusItem from '../status-item'
import BatchModal from './batch-modal'
import Completed from './completed'
import { DocumentContext } from './context'
import { DocumentTitle } from './document-title'
import Embedding from './embedding'
import { SegmentAdd } from './segment-add'

type DocumentDetailProps = {
  datasetId: string
  documentId: string
}

const NON_TERMINAL_DISPLAY_STATUSES = new Set<(typeof DisplayStatusList)[number]>(
  DisplayStatusList.filter((s) => s === 'queuing' || s === 'indexing' || s === 'paused'),
)

const DocumentDetail = ({ datasetId, documentId }: DocumentDetailProps) => {
  const [deleteOpen, setDeleteOpen] = useState(false)
  const deletion = useMutation(
    consoleQuery.datasets.byDatasetId.documents.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const router = useRouter()
  const searchParams = useSearchParams()
  const { t } = useTranslation(['common', 'datasetDocuments', 'navigation'])
  const describeRequestError = useRequestErrorDescriber()

  const isBelowSm = useMediaQuery('(width < 40rem)', {})

  const dataset = useDatasetDetailContextWithSelector((s) => s.dataset)
  const { data: currentUserId } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const embeddingAvailable = !!dataset?.embedding_available
  const datasetACLCapabilities = useMemo(
    () =>
      getDatasetACLCapabilities(dataset?.permission_keys, {
        currentUserId,
        resourceMaintainer: dataset?.maintainer,
        workspacePermissionKeys,
      }),
    [dataset?.maintainer, dataset?.permission_keys, currentUserId, workspacePermissionKeys],
  )
  const canEditDocument = datasetACLCapabilities.canEdit
  const [isMetadataPanelOpen, setIsMetadataPanelOpen] = useState(true)
  const [isMetadataDrawerOpen, setIsMetadataDrawerOpen] = useState(false)
  const showMetadata = isBelowSm ? isMetadataDrawerOpen : isMetadataPanelOpen
  const setShowMetadata = isBelowSm ? setIsMetadataDrawerOpen : setIsMetadataPanelOpen
  const [newSegmentModalVisible, setNewSegmentModalVisible] = useState(false)
  const [batchModalVisible, setBatchModalVisible] = useState(false)
  const [importJob, setImportJob] = useState<SegmentBatchImportStatusResponse>()
  const importStatus =
    importJob && isSegmentImportStatus(importJob.job_status) ? importJob.job_status : undefined
  const showNewSegmentModal = () => setNewSegmentModalVisible(true)
  const showBatchModal = () => setBatchModalVisible(true)
  const hideBatchModal = () => setBatchModalVisible(false)
  const resetImportStatus = () => setImportJob(undefined)

  const pollTimeout = useTimeout()
  const refreshSegmentsTimeout = useTimeout()
  const { mutateAsync: checkSegmentBatchImportProgress } = useMutation(
    consoleQuery.datasets.batchImportStatus.byJobId.get.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const checkProcess = async (jobID: string) => {
    await checkSegmentBatchImportProgress(
      { params: { job_id: jobID } },
      {
        onSuccess: (res) => {
          const status = isSegmentImportStatus(res.job_status) ? res.job_status : undefined
          setImportJob(res)
          if (status === segmentImportStatus.waiting || status === segmentImportStatus.processing) {
            pollTimeout.start(2500, () => {
              void checkProcess(res.job_id)
            })
          }
          if (status === segmentImportStatus.error && !res.result)
            toast.error(`${t(($) => $['list.batchModal.runError'], { ns: 'datasetDocuments' })}`)
        },
        onError: (e) => {
          const message = 'message' in e ? `: ${getErrorMessage(e) ?? e.message}` : ''
          toast.error(
            `${t(($) => $['list.batchModal.runError'], { ns: 'datasetDocuments' })}${message}`,
          )
        },
      },
    )
  }

  const { mutateAsync: segmentBatchImport } = useMutation(
    consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.batchImport.post.mutationOptions(
      { meta: { errorToast: false } },
    ),
  )
  const runBatch = async (csv: FileItem) => {
    await segmentBatchImport(
      {
        params: { dataset_id: datasetId, document_id: documentId },
        body: { upload_file_id: csv.file.id! },
      },
      {
        onSuccess: (res) => {
          setImportJob(res)
          checkProcess(res.job_id)
        },
        onError: (e) => {
          const message = 'message' in e ? `: ${getErrorMessage(e) ?? e.message}` : ''
          toast.error(
            `${t(($) => $['list.batchModal.runError'], { ns: 'datasetDocuments' })}${message}`,
          )
        },
      },
    )
  }

  const {
    data: documentDetail,
    error,
    refetch: detailMutate,
  } = useQuery(
    consoleQuery.datasets.byDatasetId.documents.byDocumentId.get.queryOptions({
      input: {
        params: { dataset_id: datasetId, document_id: documentId },
        query: { metadata: 'without' },
      },
      refetchInterval: (query) => {
        const status = query.state.data?.display_status
        if (!isDocumentDisplayStatus(status) || NON_TERMINAL_DISPLAY_STATUSES.has(status))
          return 2500
        return false
      },
    }),
  )
  const documentTitle =
    documentDetail?.name || t(($) => $['datasetMenus.documents'], { ns: 'common' })
  const datasetTitle = dataset?.name || t(($) => $['menus.datasets'], { ns: 'navigation' })
  useDocumentTitle(`${documentTitle} · ${datasetTitle}`)

  const { data: documentMetadata } = useQuery(
    consoleQuery.datasets.byDatasetId.documents.byDocumentId.get.queryOptions({
      input: {
        params: { dataset_id: datasetId, document_id: documentId },
        query: { metadata: 'only' },
      },
    }),
  )

  const backToPrev = useCallback(() => {
    const queryString = searchParams.toString()
    const backPath = `/datasets/${datasetId}/documents${queryString ? `?${queryString}` : ''}`
    router.push(backPath)
  }, [searchParams, datasetId, router])

  const isDetailLoading = !documentDetail && !error

  const displayStatus = isDocumentDisplayStatus(documentDetail?.display_status)
    ? documentDetail.display_status
    : undefined
  const embedding = !!displayStatus && NON_TERMINAL_DISPLAY_STATUSES.has(displayStatus)

  const queryClient = useQueryClient()
  const invalidDocumentList = useCallback(
    () =>
      invalidateQueryKeys(queryClient, [
        consoleQuery.datasets.byDatasetId.documents.get.key({
          input: { params: { dataset_id: datasetId } },
        }),
      ]),
    [datasetId, queryClient],
  )

  const [renameOpen, setRenameOpen] = useState(false)
  const handleOperate = useCallback(
    (operateName?: string) => {
      // Syncs run through read endpoints, which the invalidation fallback skips.
      if (operateName === 'sync') void invalidDocumentList()
      if (operateName === 'delete') {
        backToPrev()
      } else {
        detailMutate()
        // If operation is not rename, refresh the chunk list after 5 seconds
        if (operateName) {
          refreshSegmentsTimeout.start(5000, () => {
            const params = { dataset_id: datasetId, document_id: documentId }
            void invalidateQueryKeys(queryClient, [
              consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.get.key({
                input: { params },
              }),
              consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.bySegmentId.childChunks.get.key(
                { input: { params } },
              ),
            ])
          })
        }
      }
    },
    [
      invalidDocumentList,
      backToPrev,
      detailMutate,
      queryClient,
      datasetId,
      documentId,
      refreshSegmentsTimeout,
    ],
  )

  const parentMode = useMemo(() => {
    return (
      documentDetail?.document_process_rule?.rules?.parent_mode ||
      documentDetail?.dataset_process_rule?.rules?.parent_mode ||
      'paragraph'
    )
  }, [
    documentDetail?.document_process_rule?.rules?.parent_mode,
    documentDetail?.dataset_process_rule?.rules?.parent_mode,
  ])

  const isFullDocMode = useMemo(() => {
    const chunkMode = documentDetail?.doc_form
    return chunkMode === ChunkingMode.parentChild && parentMode === 'full-doc'
  }, [documentDetail?.doc_form, parentMode])

  const contextValue = useMemo(
    () => ({
      datasetId,
      documentId,
      docForm: documentDetail?.doc_form as ChunkingMode,
      parentMode,
      canEdit: canEditDocument,
    }),
    [datasetId, documentId, documentDetail?.doc_form, parentMode, canEditDocument],
  )

  const statusDetail = useMemo(
    () => ({
      enabled: documentDetail?.enabled || false,
      archived: documentDetail?.archived || false,
      id: documentId,
    }),
    [documentDetail?.enabled, documentDetail?.archived, documentId],
  )

  const operationsDetail = useMemo(
    () => ({
      name: documentDetail?.name || '',
      enabled: documentDetail?.enabled || false,
      archived: documentDetail?.archived || false,
      id: documentId,
      data_source_type: documentDetail?.data_source_type || '',
      data_source_info: documentDetail?.data_source_info,
      doc_form: documentDetail?.doc_form || '',
    }),
    [
      documentDetail?.name,
      documentDetail?.enabled,
      documentDetail?.archived,
      documentId,
      documentDetail?.data_source_type,
      documentDetail?.data_source_info,
      documentDetail?.doc_form,
    ],
  )

  const docDetail = useMemo((): DocumentDetailResponse | undefined => {
    if (!documentDetail) return undefined
    return {
      ...documentDetail,
      ...documentMetadata,
      doc_type: documentMetadata?.doc_type === 'others' ? '' : documentMetadata?.doc_type,
    }
  }, [documentDetail, documentMetadata])

  const metadataPanel = docDetail && (
    <Metadata
      className={cn(isBelowSm && 'w-full')}
      datasetId={datasetId}
      documentId={documentId}
      docDetail={docDetail}
      canEdit={canEditDocument}
    />
  )

  const backButtonLabel = t(($) => $['operation.back'], { ns: 'common' })
  const metadataToggleLabel = `${
    showMetadata
      ? t(($) => $['operation.close'], { ns: 'common' })
      : t(($) => $['operation.view'], { ns: 'common' })
  } ${t(($) => $['metadata.title'], { ns: 'datasetDocuments' })}`

  return (
    <ContextSelectorProvider context={DocumentContext} value={contextValue}>
      <div className="flex h-full flex-col bg-background-default">
        <div className="flex min-h-16 flex-wrap items-center justify-between border-b border-b-divider-subtle py-2.5 ps-3 pe-4">
          <button
            type="button"
            aria-label={backButtonLabel}
            title={backButtonLabel}
            onClick={backToPrev}
            className="flex size-8 shrink-0 items-center justify-center rounded-full border-none bg-transparent p-0 hover:bg-components-button-tertiary-bg focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid"
          >
            <span
              aria-hidden="true"
              className="i-ri-arrow-left-line size-4 text-components-button-ghost-text hover:text-text-tertiary"
            />
          </button>
          <DocumentTitle
            datasetId={datasetId}
            document={documentDetail}
            wrapperCls="me-2"
            parentMode={parentMode}
          />
          <div className="flex flex-wrap items-center">
            {embeddingAvailable &&
              canEditDocument &&
              documentDetail &&
              !documentDetail.archived &&
              !isFullDocMode && (
                <>
                  <SegmentAdd
                    importStatus={importStatus}
                    result={importJob?.result}
                    clearImportStatus={resetImportStatus}
                    showNewSegmentModal={showNewSegmentModal}
                    showBatchModal={showBatchModal}
                    embedding={embedding}
                  />
                  <Separator decorative orientation="vertical" className="mx-3 h-3.5" />
                </>
              )}
            {documentDetail && (
              <StatusItem
                status={displayStatus ?? 'available'}
                scene="detail"
                errorMessage={documentDetail.error || ''}
                textCls="font-semibold text-xs uppercase"
                detail={statusDetail}
                datasetId={datasetId}
                onUpdate={handleOperate}
                canEdit={canEditDocument}
              />
            )}
            <Dialog
              open={renameOpen}
              onOpenChange={(open, details) => {
                if (!open && queryClient.isMutating(documentRenameFilter(datasetId, documentId)))
                  details.cancel()
                else setRenameOpen(open)
              }}
            >
              <DialogContent>
                <RenameDocumentForm
                  key={documentId}
                  document={operationsDetail}
                  datasetId={datasetId}
                  onRenamed={() => setRenameOpen(false)}
                />
              </DialogContent>
            </Dialog>
            <Operations
              onRename={() => setRenameOpen(true)}
              scene="detail"
              embeddingAvailable={embeddingAvailable}
              detail={operationsDetail}
              datasetId={datasetId}
              onUpdate={handleOperate}
              onDelete={() => setDeleteOpen(true)}
              className="w-50!"
              canEdit={canEditDocument}
              canDownload={datasetACLCapabilities.canDocumentDownload}
              canDelete={datasetACLCapabilities.canDeleteFile}
              canViewSettings={canEditDocument}
            />
            <IconButton
              variant="secondary"
              size="lg"
              aria-label={metadataToggleLabel}
              aria-expanded={showMetadata}
              title={metadataToggleLabel}
              className="ms-2"
              onClick={() => setShowMetadata(!showMetadata)}
            >
              {showMetadata ? (
                <span
                  aria-hidden="true"
                  className="i-ri-layout-left-2-line size-4 text-components-button-secondary-text"
                />
              ) : (
                <span
                  aria-hidden="true"
                  className="i-ri-layout-right-2-line size-4 text-components-button-secondary-text"
                />
              )}
            </IconButton>
          </div>
        </div>
        {!!importJob?.result?.errors.length && (
          <ul
            aria-live="polite"
            className="max-h-32 shrink-0 overflow-y-auto border-b border-divider-subtle px-4 py-2 system-sm-regular text-text-secondary"
          >
            {importJob.result.errors.map(({ row, message }) => (
              <li key={`${row}-${message}`}>
                {row != null && (
                  <span className="me-1 font-medium">
                    {t(($) => $['list.batchModal.line'], { ns: 'datasetDocuments', row })}
                  </span>
                )}
                {message}
              </li>
            ))}
          </ul>
        )}
        <div className="flex flex-1 flex-row" style={{ height: 'calc(100% - 4rem)' }}>
          {isDetailLoading ? (
            <LoadingPlaceholder className="h-full" />
          ) : (
            <div
              className={cn(
                'flex h-full min-w-0 grow flex-col',
                !embedding && isFullDocMode && 'relative px-11 pt-4',
                !embedding && !isFullDocMode && 'relative ps-5 pe-11 pt-3',
              )}
            >
              {embedding ? (
                <Embedding
                  detailUpdate={detailMutate}
                  indexingType={dataset?.indexing_technique ?? undefined}
                  retrievalMethod={dataset?.retrieval_model_dict?.search_method}
                />
              ) : (
                <Completed
                  embeddingAvailable={embeddingAvailable}
                  showNewSegmentModal={newSegmentModalVisible}
                  onNewSegmentModalChange={setNewSegmentModalVisible}
                  importStatus={importStatus}
                  archived={documentDetail?.archived ?? undefined}
                />
              )}
            </div>
          )}
          {isBelowSm ? (
            <Sheet open={isMetadataDrawerOpen} onOpenChange={setIsMetadataDrawerOpen}>
              <SheetContent className="w-96">
                <SheetHeader>
                  <SheetTitle>
                    {t(($) => $['metadata.title'], { ns: 'datasetDocuments' })}
                  </SheetTitle>
                  <SheetHeaderCloseButton
                    aria-label={t(($) => $['operation.close'], { ns: 'common' })}
                  />
                </SheetHeader>
                <SheetBody>{metadataPanel}</SheetBody>
              </SheetContent>
            </Sheet>
          ) : (
            isMetadataPanelOpen &&
            metadataPanel && (
              <ScrollArea className="mt-3 min-h-0 shrink-0 overflow-hidden">
                <ScrollAreaViewport className="overscroll-contain">
                  {/* Reserve space at inline-end for the 12px overlay scrollbar. */}
                  <ScrollAreaContent className="pe-3 pb-3">{metadataPanel}</ScrollAreaContent>
                </ScrollAreaViewport>
                <ScrollAreaScrollbar orientation="vertical">
                  <ScrollAreaThumb />
                </ScrollAreaScrollbar>
              </ScrollArea>
            )
          )}
        </div>
        <BatchModal
          isShow={batchModalVisible}
          onCancel={hideBatchModal}
          onConfirm={runBatch}
          docForm={documentDetail?.doc_form as ChunkingMode}
        />
        <AlertDialog
          open={deleteOpen}
          onOpenChange={(open, details) => {
            if (!open && deletion.isPending) {
              details.cancel()
              return
            }
            setDeleteOpen(open)
          }}
          onOpenChangeComplete={(open) => {
            if (!open) deletion.reset()
          }}
        >
          <AlertDialogContent>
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
                  if (deletion.isPending) return
                  deletion.mutate(
                    { params: { dataset_id: datasetId }, query: { document_id: [documentId] } },
                    {
                      onSuccess: () => {
                        setDeleteOpen(false)
                        backToPrev()
                      },
                    },
                  )
                }}
              >
                {t(($) => $['operation.sure'], { ns: 'common' })}
              </AlertDialogConfirmButton>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </div>
    </ContextSelectorProvider>
  )
}

export default DocumentDetail
