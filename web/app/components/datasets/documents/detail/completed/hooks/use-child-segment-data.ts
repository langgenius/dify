import type {
  ChildChunkListResponse,
  ChildChunkResponse,
  SegmentResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import type { SegmentUpdater } from '@/models/datasets'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { useEventEmitterContextContext } from '@/context/event-emitter'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import { getErrorMessage } from '@/utils/error-message'
import { useDocumentContext } from '../../context'

type UseChildSegmentDataOptions = {
  searchValue: string
  currentPage: number
  limit: number
  segments: SegmentResponse[]
  currChunkId: string
  isFullDocMode: boolean
  onCloseChildSegmentDetail: () => void
  updateSegmentInCache: (
    segmentId: string,
    updater: (seg: SegmentResponse) => SegmentResponse,
  ) => void
}
type UseChildSegmentDataReturn = {
  childSegments: ChildChunkResponse[]
  isLoadingChildSegmentList: boolean
  isPlaceholderChildSegmentList: boolean
  childChunkListData: ChildChunkListResponse | undefined
  childSegmentListRef: React.RefObject<HTMLDivElement | null>
  needScrollToBottom: React.RefObject<boolean>
  // Operations
  onDeleteChildChunk: (segmentId: string, childChunkId: string) => Promise<void>
  handleUpdateChildChunk: (
    segmentId: string,
    childChunkId: string,
    content: string,
  ) => Promise<void>
  onSaveNewChildChunk: (newChildChunk?: ChildChunkResponse) => void
  resetChildList: () => void
  viewNewlyAddedChildChunk: () => void
}
export const useChildSegmentData = (
  options: UseChildSegmentDataOptions,
): UseChildSegmentDataReturn => {
  const {
    searchValue,
    currentPage,
    limit,
    segments,
    currChunkId,
    isFullDocMode,
    onCloseChildSegmentDetail,
    updateSegmentInCache,
  } = options
  const { t } = useTranslation(['common', 'datasetDocuments'])
  const { eventEmitter } = useEventEmitterContextContext()
  const queryClient = useQueryClient()
  const { datasetId = '', documentId = '', parentMode } = useDocumentContext()
  const childSegmentListRef = useRef<HTMLDivElement>(null)
  const needScrollToBottom = useRef(false)
  // Build query params
  const queryParams = useMemo(
    () => ({
      page: currentPage === 0 ? 1 : currentPage,
      limit,
      keyword: searchValue,
    }),
    [currentPage, limit, searchValue],
  )
  const segmentId = segments[0]?.id || ''
  const hasSegments = segments.length > 0
  const childSegmentListQuery = useMemo(
    () =>
      consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.bySegmentId.childChunks.get.queryOptions(
        {
          input: {
            params: { dataset_id: datasetId, document_id: documentId, segment_id: segmentId },
            query: queryParams,
          },
          enabled: isFullDocMode && hasSegments,
          placeholderData: keepPreviousDataForKey(
            consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.bySegmentId.childChunks.get.key(
              {
                input: {
                  params: { dataset_id: datasetId, document_id: documentId, segment_id: segmentId },
                },
                type: 'query',
              },
            ),
          ),
        },
      ),
    [datasetId, documentId, segmentId, queryParams, isFullDocMode, hasSegments],
  )
  // Query key for optimistic updates
  const currentQueryKey = childSegmentListQuery.queryKey
  const {
    isLoading: isLoadingChildSegmentList,
    isPlaceholderData: isPlaceholderChildSegmentList,
    data: childChunkListData,
  } = useQuery(childSegmentListQuery)
  // Derive child segments from query data
  const childSegments = useMemo(() => childChunkListData?.data || [], [childChunkListData])
  const invalidChildSegmentList = useCallback(() => {
    void invalidateQueryKeys(queryClient, [
      consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.bySegmentId.childChunks.get.key(
        { input: { params: { dataset_id: datasetId, document_id: documentId } } },
      ),
    ])
  }, [queryClient, datasetId, documentId])
  // Scroll to bottom when child segments change
  useEffect(() => {
    if (childSegmentListRef.current && needScrollToBottom.current) {
      childSegmentListRef.current.scrollTo({
        top: childSegmentListRef.current.scrollHeight,
        behavior: 'smooth',
      })
      needScrollToBottom.current = false
    }
  }, [childSegments])
  const resetChildList = useCallback(() => {
    invalidChildSegmentList()
  }, [invalidChildSegmentList])
  // Optimistic update helper for child segments
  const updateChildSegmentInCache = useCallback(
    (childChunkId: string, updater: (chunk: ChildChunkResponse) => ChildChunkResponse) => {
      queryClient.setQueryData(currentQueryKey, (old) => {
        if (!old) return old
        return {
          ...old,
          data: old.data.map((chunk) => (chunk.id === childChunkId ? updater(chunk) : chunk)),
        }
      })
    },
    [queryClient, currentQueryKey],
  )
  // Mutations
  const { mutateAsync: deleteChildSegment } = useMutation(
    consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.bySegmentId.childChunks.byChildChunkId.delete.mutationOptions(
      { meta: { errorToast: false } },
    ),
  )
  const { mutateAsync: updateChildSegment } = useMutation(
    consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.bySegmentId.childChunks.byChildChunkId.patch.mutationOptions(),
  )
  const onDeleteChildChunk = useCallback(
    async (segmentIdParam: string, childChunkId: string) => {
      await deleteChildSegment(
        {
          params: {
            dataset_id: datasetId,
            document_id: documentId,
            segment_id: segmentIdParam,
            child_chunk_id: childChunkId,
          },
        },
        {
          onSuccess: () => {
            toast.success(t(($) => $['actionMsg.modifiedSuccessfully'], { ns: 'common' }))
            // The full-document child list refreshes with the invalidation fallback.
            if (parentMode === 'paragraph') {
              // Update parent segment's child_chunks in cache
              updateSegmentInCache(segmentIdParam, (seg) => ({
                ...seg,
                child_chunks: seg.child_chunks?.filter((chunk) => chunk.id !== childChunkId),
              }))
            }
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
    [datasetId, documentId, parentMode, deleteChildSegment, updateSegmentInCache, t],
  )
  const handleUpdateChildChunk = useCallback(
    async (segmentIdParam: string, childChunkId: string, content: string) => {
      const params: SegmentUpdater = { content: '' }
      if (!content.trim()) {
        toast.error(t(($) => $['segment.contentEmpty'], { ns: 'datasetDocuments' }))
        return
      }
      params.content = content
      eventEmitter?.emit('update-child-segment')
      await updateChildSegment(
        {
          params: {
            dataset_id: datasetId,
            document_id: documentId,
            segment_id: segmentIdParam,
            child_chunk_id: childChunkId,
          },
          body: params,
        },
        {
          onSuccess: (res) => {
            onCloseChildSegmentDetail()
            if (parentMode === 'paragraph') {
              // Update parent segment's child_chunks in cache
              updateSegmentInCache(segmentIdParam, (seg) => ({
                ...seg,
                child_chunks: seg.child_chunks?.map((childSeg) =>
                  childSeg.id === childChunkId
                    ? {
                        ...childSeg,
                        content: res.data.content,
                        type: res.data.type,
                        word_count: res.data.word_count,
                        updated_at: res.data.updated_at,
                      }
                    : childSeg,
                ),
              }))
            } else {
              updateChildSegmentInCache(childChunkId, (chunk) => ({
                ...chunk,
                content: res.data.content,
                type: res.data.type,
                word_count: res.data.word_count,
                updated_at: res.data.updated_at,
              }))
            }
          },
          onSettled: () => {
            eventEmitter?.emit('update-child-segment-done')
          },
        },
      )
    },
    [
      datasetId,
      documentId,
      parentMode,
      updateChildSegment,
      eventEmitter,
      onCloseChildSegmentDetail,
      updateSegmentInCache,
      updateChildSegmentInCache,
      t,
    ],
  )
  // The segment lists, including the full-document child list, refresh with the invalidation
  // fallback.
  const onSaveNewChildChunk = useCallback(
    (newChildChunk?: ChildChunkResponse) => {
      if (parentMode !== 'paragraph') return
      // Update parent segment's child_chunks in cache
      updateSegmentInCache(currChunkId, (seg) => ({
        ...seg,
        child_chunks: [...(seg.child_chunks || []), newChildChunk!],
      }))
    },
    [parentMode, currChunkId, updateSegmentInCache],
  )
  const viewNewlyAddedChildChunk = useCallback(() => {
    const totalPages = childChunkListData?.total_pages || 0
    const total = childChunkListData?.total || 0
    const newPage = Math.ceil((total + 1) / limit)
    needScrollToBottom.current = true
    if (newPage > totalPages) return
    resetChildList()
  }, [childChunkListData, limit, resetChildList])
  return {
    childSegments,
    isLoadingChildSegmentList,
    isPlaceholderChildSegmentList,
    childChunkListData,
    childSegmentListRef,
    needScrollToBottom,
    onDeleteChildChunk,
    handleUpdateChildChunk,
    onSaveNewChildChunk,
    resetChildList,
    viewNewlyAddedChildChunk,
  }
}
