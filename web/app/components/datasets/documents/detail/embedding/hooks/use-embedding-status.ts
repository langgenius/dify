import type { DocumentStatusResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { MutationMeta } from '@tanstack/react-query'
import { queryOptions, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useRef } from 'react'
import { fetchIndexingStatus, pauseDocIndexing, resumeDocIndexing } from '@/service/datasets'
import { invalidateQueryKeys } from '@/service/query-invalidation'

const NAME_SPACE = 'embedding'

const EMBEDDING_STATUSES = ['indexing', 'splitting', 'parsing', 'cleaning'] as const
const TERMINAL_STATUSES = ['completed', 'error', 'paused'] as const

export const isEmbeddingStatus = (status?: string): boolean => {
  return EMBEDDING_STATUSES.includes(status as (typeof EMBEDDING_STATUSES)[number])
}

export const isTerminalStatus = (status?: string): boolean => {
  return TERMINAL_STATUSES.includes(status as (typeof TERMINAL_STATUSES)[number])
}

export const calculatePercent = (completed?: number, total?: number): number => {
  if (!total || total === 0) return 0
  const percent = Math.round(((completed || 0) * 100) / total)
  return Math.min(percent, 100)
}

type UseEmbeddingStatusOptions = {
  datasetId?: string
  documentId?: string
  enabled?: boolean
  onComplete?: () => void
}

export const useEmbeddingStatus = ({
  datasetId,
  documentId,
  enabled = true,
  onComplete,
}: UseEmbeddingStatusOptions) => {
  const queryClient = useQueryClient()
  const isPolling = useRef(false)
  const onCompleteRef = useRef(onComplete)

  useEffect(() => {
    onCompleteRef.current = onComplete
  }, [onComplete])

  const statusQueryOptions = useMemo(
    () =>
      queryOptions({
        queryKey: [NAME_SPACE, 'indexing-status', datasetId, documentId] as const,
        queryFn: async (): Promise<DocumentStatusResponse | null> =>
          fetchIndexingStatus({ datasetId: datasetId!, documentId: documentId! }),
        refetchInterval: (query) => {
          const status = query.state.data?.indexing_status
          if (isTerminalStatus(status)) {
            return false
          }
          return 2500
        },
        refetchOnWindowFocus: false,
      }),
    [datasetId, documentId],
  )

  const query = useQuery({
    ...statusQueryOptions,
    enabled: enabled && !!datasetId && !!documentId,
  })

  const status = query.data?.indexing_status || ''
  const isEmbedding = isEmbeddingStatus(status)
  const isCompleted = status === 'completed'
  const isPaused = status === 'paused'
  const isError = status === 'error'
  const percent = calculatePercent(
    query.data?.completed_segments ?? undefined,
    query.data?.total_segments ?? undefined,
  )

  // Handle completion callback
  useEffect(() => {
    if (isTerminalStatus(status) && isPolling.current) {
      isPolling.current = false
      onCompleteRef.current?.()
    }
    if (isEmbedding) {
      isPolling.current = true
    }
  }, [status, isEmbedding])

  const invalidate = useCallback(() => {
    void invalidateQueryKeys(queryClient, [statusQueryOptions.queryKey])
  }, [queryClient, statusQueryOptions.queryKey])

  const resetStatus = useCallback(() => {
    queryClient.setQueryData(statusQueryOptions.queryKey, null)
  }, [queryClient, statusQueryOptions.queryKey])

  return {
    data: query.data,
    isLoading: query.isLoading,
    isEmbedding,
    isCompleted,
    isPaused,
    isError,
    percent,
    invalidate,
    resetStatus,
    refetch: query.refetch,
  }
}

type UsePauseResumeOptions = {
  meta?: MutationMeta
  datasetId?: string
  documentId?: string
  onSuccess?: () => void
  onError?: (error: Error) => void
}

export const usePauseIndexing = ({
  meta,
  datasetId,
  documentId,
  onSuccess,
  onError,
}: UsePauseResumeOptions) => {
  return useMutation({
    mutationKey: [NAME_SPACE, 'pause', datasetId, documentId],
    meta,
    mutationFn: () => pauseDocIndexing({ datasetId: datasetId!, documentId: documentId! }),
    onSuccess,
    onError,
  })
}

export const useResumeIndexing = ({
  meta,
  datasetId,
  documentId,
  onSuccess,
  onError,
}: UsePauseResumeOptions) => {
  return useMutation({
    mutationKey: [NAME_SPACE, 'resume', datasetId, documentId],
    meta,
    mutationFn: () => resumeDocIndexing({ datasetId: datasetId!, documentId: documentId! }),
    onSuccess,
    onError,
  })
}
