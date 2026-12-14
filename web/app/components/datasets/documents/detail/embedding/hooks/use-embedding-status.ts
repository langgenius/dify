import type { MutationMeta } from '@tanstack/react-query'
import { skipToken, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useRef } from 'react'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'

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

  const hasDocumentTarget = Boolean(datasetId && documentId)

  const statusQueryOptions = useMemo(
    () =>
      consoleQuery.datasets.byDatasetId.documents.byDocumentId.indexingStatus.get.queryOptions({
        input: hasDocumentTarget
          ? { params: { dataset_id: datasetId!, document_id: documentId! } }
          : skipToken,
        enabled: enabled && hasDocumentTarget,
        refetchInterval: (query) => {
          const status = query.state.data?.indexing_status
          if (isTerminalStatus(status)) {
            return false
          }
          return 2500
        },
        refetchOnWindowFocus: false,
      }),
    [datasetId, documentId, enabled, hasDocumentTarget],
  )

  const query = useQuery(statusQueryOptions)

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
    void queryClient.resetQueries({ queryKey: statusQueryOptions.queryKey, exact: true })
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

const useDocumentProcessingMutation = (
  operation:
    | typeof consoleQuery.datasets.byDatasetId.documents.byDocumentId.processing.pause.patch
    | typeof consoleQuery.datasets.byDatasetId.documents.byDocumentId.processing.resume.patch,
  { meta, datasetId, documentId, onSuccess, onError }: UsePauseResumeOptions,
) => {
  const mutation = useMutation(
    operation.mutationOptions({
      meta,
      onSuccess,
      onError,
    }),
  )
  const { mutate: triggerMutate, mutateAsync: triggerMutateAsync } = mutation
  const mutate = useCallback(
    () => triggerMutate({ params: { dataset_id: datasetId!, document_id: documentId! } }),
    [datasetId, documentId, triggerMutate],
  )
  const mutateAsync = useCallback(
    () => triggerMutateAsync({ params: { dataset_id: datasetId!, document_id: documentId! } }),
    [datasetId, documentId, triggerMutateAsync],
  )

  return {
    ...mutation,
    mutate,
    mutateAsync,
  }
}

export const usePauseIndexing = (options: UsePauseResumeOptions) =>
  useDocumentProcessingMutation(
    consoleQuery.datasets.byDatasetId.documents.byDocumentId.processing.pause.patch,
    options,
  )

export const useResumeIndexing = (options: UsePauseResumeOptions) =>
  useDocumentProcessingMutation(
    consoleQuery.datasets.byDatasetId.documents.byDocumentId.processing.resume.patch,
    options,
  )
