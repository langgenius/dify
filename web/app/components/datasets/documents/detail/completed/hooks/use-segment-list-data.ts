import type {
  ConsoleSegmentListResponse,
  SegmentResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import type { Query } from '@tanstack/react-query'
import type { FileEntity } from '@/app/components/datasets/common/image-uploader/types'
import type { SegmentUpdater } from '@/models/datasets'
import type { SegmentImportStatus } from '@/types/dataset'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useEffectEvent, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { useEventEmitterContextContext } from '@/context/event-emitter'
import { ChunkingMode } from '@/models/datasets'
import { usePathname } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import { segmentImportStatus } from '@/types/dataset'
import { getErrorMessage } from '@/utils/error-message'
import { formatNumber } from '@/utils/format'
import { useDocumentContext } from '../../context'

const DEFAULT_LIMIT = 10
type UseSegmentListDataOptions = {
  searchValue: string
  selectedStatus: boolean | 'all'
  selectedSegmentIds: string[]
  importStatus: SegmentImportStatus | undefined
  currentPage: number
  limit: number
  onCloseSegmentDetailIfCurrent: (expectedSegmentId: string) => void
  clearSelection: () => void
}
type UseSegmentListDataReturn = {
  segments: SegmentResponse[]
  isLoadingSegmentList: boolean
  isPlaceholderSegmentList: boolean
  segmentListData: ConsoleSegmentListResponse | undefined
  totalText: string
  isFullDocMode: boolean
  segmentListRef: React.RefObject<HTMLDivElement | null>
  needScrollToBottom: React.RefObject<boolean>
  // Operations
  onChangeSwitch: (enable: boolean, segId?: string) => Promise<void>
  onDelete: (segId?: string) => Promise<void>
  handleUpdateSegment: (
    segmentId: string,
    question: string,
    answer: string,
    keywords: string[],
    attachments: FileEntity[],
    summary?: string,
    needRegenerate?: boolean,
  ) => Promise<void>
  resetList: () => void
  viewNewlyAddedChunk: () => void
  invalidSegmentList: () => void
  updateSegmentInCache: (
    segmentId: string,
    updater: (seg: SegmentResponse) => SegmentResponse,
  ) => void
}
export const useSegmentListData = (
  options: UseSegmentListDataOptions,
): UseSegmentListDataReturn => {
  const {
    searchValue,
    selectedStatus,
    selectedSegmentIds,
    importStatus,
    currentPage,
    limit,
    onCloseSegmentDetailIfCurrent,
    clearSelection,
  } = options
  const { t } = useTranslation(['common', 'datasetDocuments'])
  const pathname = usePathname()
  const { eventEmitter } = useEventEmitterContextContext()
  const queryClient = useQueryClient()
  const datasetId = useDocumentContext((s) => s.datasetId) || ''
  const documentId = useDocumentContext((s) => s.documentId) || ''
  const docForm = useDocumentContext((s) => s.docForm)
  const parentMode = useDocumentContext((s) => s.parentMode)
  const segmentListRef = useRef<HTMLDivElement>(null)
  const needScrollToBottom = useRef(false)
  const isFullDocMode = useMemo(() => {
    return docForm === ChunkingMode.parentChild && parentMode === 'full-doc'
  }, [docForm, parentMode])
  // Build query params
  const queryParams = useMemo(
    () => ({
      page: isFullDocMode ? 1 : currentPage,
      limit: isFullDocMode ? DEFAULT_LIMIT : limit,
      keyword: isFullDocMode ? '' : searchValue,
      enabled: selectedStatus,
    }),
    [isFullDocMode, currentPage, limit, searchValue, selectedStatus],
  )
  const segmentListQuery =
    consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.get.queryOptions({
      input: {
        params: { dataset_id: datasetId, document_id: documentId },
        query: { ...queryParams, enabled: String(queryParams.enabled) },
      },
      placeholderData: keepPreviousDataForKey(
        consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.get.key({
          input: { params: { dataset_id: datasetId, document_id: documentId } },
          type: 'query',
        }),
      ),
    })
  // Query key for optimistic updates
  const currentQueryKey = segmentListQuery.queryKey
  const {
    isLoading: isLoadingSegmentList,
    isPlaceholderData: isPlaceholderSegmentList,
    data: segmentListData,
  } = useQuery(segmentListQuery)
  // Derive segments from query data
  const segments = useMemo(() => segmentListData?.data || [], [segmentListData])
  const segmentListPrefixKey = useMemo(
    () =>
      consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.get.key({
        input: { params: { dataset_id: datasetId, document_id: documentId } },
      }),
    [datasetId, documentId],
  )
  const invalidSegmentList = useCallback(() => {
    void invalidateQueryKeys(queryClient, [segmentListPrefixKey])
  }, [queryClient, segmentListPrefixKey])
  // Scroll to bottom when needed
  useEffect(() => {
    if (segmentListRef.current && needScrollToBottom.current) {
      segmentListRef.current.scrollTo({
        top: segmentListRef.current.scrollHeight,
        behavior: 'smooth',
      })
      needScrollToBottom.current = false
    }
  }, [segments])
  const hasMountedRef = useRef(false)
  // On mount, mark already-cached pages and filters stale without cancelling or duplicating an
  // initial load; `refetchOnMount: 'always'` revalidates the active query while switching back
  // to any other cached variant refetches it instead of serving stale data.
  useEffect(() => {
    if (hasMountedRef.current) return
    hasMountedRef.current = true
    const cachedSegmentFilters = {
      queryKey: segmentListPrefixKey,
      predicate: (query: Query) => query.state.data !== undefined,
    }
    if (queryClient.getQueryCache().findAll(cachedSegmentFilters).length === 0) return
    void invalidateQueryKeys(queryClient, [segmentListPrefixKey], {
      predicate: cachedSegmentFilters.predicate,
      refetchType: 'none',
    })
  }, [queryClient, segmentListPrefixKey])
  const onResetList = useEffectEvent(() => {
    clearSelection()
    invalidSegmentList()
  })
  const prevPathnameRef = useRef(pathname)
  // Reset list on pathname change
  useEffect(() => {
    if (prevPathnameRef.current === pathname) return
    prevPathnameRef.current = pathname
    onResetList()
  }, [pathname])
  // Reset list on import completion
  useEffect(() => {
    if (importStatus === segmentImportStatus.completed) onResetList()
  }, [importStatus])
  const resetList = useCallback(() => {
    clearSelection()
    invalidSegmentList()
  }, [clearSelection, invalidSegmentList])
  // Optimistic update helper using React Query's setQueryData
  const updateSegmentInCache = useCallback(
    (segmentId: string, updater: (seg: SegmentResponse) => SegmentResponse) => {
      queryClient.setQueryData(currentQueryKey, (old) => {
        if (!old) return old
        return {
          ...old,
          data: old.data.map((seg) => (seg.id === segmentId ? updater(seg) : seg)),
        }
      })
    },
    [queryClient, currentQueryKey],
  )
  // Batch update helper
  const updateSegmentsInCache = useCallback(
    (segmentIds: string[], updater: (seg: SegmentResponse) => SegmentResponse) => {
      queryClient.setQueryData(currentQueryKey, (old) => {
        if (!old) return old
        return {
          ...old,
          data: old.data.map((seg) => (segmentIds.includes(seg.id) ? updater(seg) : seg)),
        }
      })
    },
    [queryClient, currentQueryKey],
  )
  // Mutations
  const { mutateAsync: switchSegments } = useMutation(
    consoleQuery.datasets.byDatasetId.documents.byDocumentId.segment.byAction.patch.mutationOptions(
      { meta: { errorToast: false } },
    ),
  )
  const { mutateAsync: deleteSegment } = useMutation(
    consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: updateSegment } = useMutation(
    consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.bySegmentId.patch.mutationOptions(),
  )
  const onChangeSwitch = useCallback(
    async (enable: boolean, segId?: string) => {
      const targetIds = segId ? [segId] : selectedSegmentIds
      await switchSegments(
        {
          params: {
            dataset_id: datasetId,
            document_id: documentId,
            action: enable ? 'enable' : 'disable',
          },
          query: { segment_id: targetIds },
        },
        {
          onSuccess: () => {
            // A single segment is toggled from its switch, which already shows the result.
            if (!segId)
              toast.success(t(($) => $['actionMsg.modifiedSuccessfully'], { ns: 'common' }))
            // Shown at once; the invalidation fallback then refetches the lists.
            updateSegmentsInCache(targetIds, (seg) => ({ ...seg, enabled: enable }))
          },
          onError: (error) => {
            toast.error(
              getErrorMessage(error) ??
                t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
            )
          },
        },
      )
    },
    [datasetId, documentId, selectedSegmentIds, switchSegments, t, updateSegmentsInCache],
  )
  const onDelete = useCallback(
    async (segId?: string) => {
      const targetIds = segId ? [segId] : selectedSegmentIds
      await deleteSegment(
        {
          params: { dataset_id: datasetId, document_id: documentId },
          query: { segment_id: targetIds },
        },
        {
          onSuccess: () => {
            toast.success(t(($) => $['actionMsg.modifiedSuccessfully'], { ns: 'common' }))
            clearSelection()
          },
          onError: (error) => {
            toast.error(
              getErrorMessage(error) ??
                t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
            )
          },
        },
      )
    },
    [datasetId, documentId, selectedSegmentIds, deleteSegment, clearSelection, t],
  )
  const handleUpdateSegment = useCallback(
    async (
      segmentId: string,
      question: string,
      answer: string,
      keywords: string[],
      attachments: FileEntity[],
      summary?: string,
      needRegenerate = false,
    ) => {
      const params: SegmentUpdater = { content: '', attachment_ids: [] }
      // Validate and build params based on doc form
      if (docForm === ChunkingMode.qa) {
        if (!question.trim()) {
          toast.error(t(($) => $['segment.questionEmpty'], { ns: 'datasetDocuments' }))
          return
        }
        if (!answer.trim()) {
          toast.error(t(($) => $['segment.answerEmpty'], { ns: 'datasetDocuments' }))
          return
        }
        params.content = question
        params.answer = answer
      } else {
        if (!question.trim()) {
          toast.error(t(($) => $['segment.contentEmpty'], { ns: 'datasetDocuments' }))
          return
        }
        params.content = question
      }
      if (keywords.length) params.keywords = keywords
      if (attachments.length) {
        const notAllUploaded = attachments.some((item) => !item.uploadedId)
        if (notAllUploaded) {
          toast.error(t(($) => $['segment.allFilesUploaded'], { ns: 'datasetDocuments' }))
          return
        }
        params.attachment_ids = attachments.map((item) => item.uploadedId!)
      }
      params.summary = summary ?? ''
      if (needRegenerate) params.regenerate_child_chunks = needRegenerate
      eventEmitter?.emit('update-segment')
      await updateSegment(
        {
          params: { dataset_id: datasetId, document_id: documentId, segment_id: segmentId },
          body: params,
        },
        {
          onSuccess(res) {
            toast.success(t(($) => $['actionMsg.modifiedSuccessfully'], { ns: 'common' }))
            if (!needRegenerate) onCloseSegmentDetailIfCurrent(segmentId)
            updateSegmentInCache(segmentId, (seg) => ({
              ...seg,
              answer: res.data.answer,
              content: res.data.content,
              sign_content: res.data.sign_content,
              keywords: res.data.keywords,
              attachments: res.data.attachments,
              summary: res.data.summary,
              word_count: res.data.word_count,
              hit_count: res.data.hit_count,
              enabled: res.data.enabled,
              updated_at: res.data.updated_at,
              child_chunks: res.data.child_chunks,
            }))
            eventEmitter?.emit('update-segment-success')
          },
          onSettled() {
            eventEmitter?.emit('update-segment-done')
          },
        },
      )
    },
    [
      datasetId,
      documentId,
      docForm,
      updateSegment,
      eventEmitter,
      onCloseSegmentDetailIfCurrent,
      updateSegmentInCache,
      t,
    ],
  )
  const viewNewlyAddedChunk = useCallback(() => {
    const totalPages = segmentListData?.total_pages || 0
    const total = segmentListData?.total || 0
    const newPage = Math.ceil((total + 1) / limit)
    needScrollToBottom.current = true
    if (newPage > totalPages) return
    resetList()
  }, [segmentListData, limit, resetList])
  // Compute total text for display
  const totalText = useMemo(() => {
    const isSearch = searchValue !== '' || selectedStatus !== 'all'
    if (!isSearch) {
      const total = segmentListData?.total ? formatNumber(segmentListData.total) : '--'
      const count = total === '--' ? 0 : segmentListData!.total
      const translationKey =
        docForm === ChunkingMode.parentChild && parentMode === 'paragraph'
          ? ('segment.parentChunks' as const)
          : ('segment.chunks' as const)
      return `${total} ${t(($) => $[translationKey], { ns: 'datasetDocuments', count })}`
    }
    const total =
      typeof segmentListData?.total === 'number' ? formatNumber(segmentListData.total) : 0
    const count = segmentListData?.total || 0
    return `${total} ${t(($) => $['segment.searchResults'], { ns: 'datasetDocuments', count })}`
  }, [segmentListData, docForm, parentMode, searchValue, selectedStatus, t])
  return {
    segments,
    isLoadingSegmentList,
    isPlaceholderSegmentList,
    segmentListData,
    totalText,
    isFullDocMode,
    segmentListRef,
    needScrollToBottom,
    onChangeSwitch,
    onDelete,
    handleUpdateSegment,
    resetList,
    viewNewlyAddedChunk,
    invalidSegmentList,
    updateSegmentInCache,
  }
}
