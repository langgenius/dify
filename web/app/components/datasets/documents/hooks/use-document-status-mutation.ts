import type { DocumentStatusFields } from '@/service/console/document-status'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useCallback, useRef, useState, useSyncExternalStore } from 'react'
import { consoleQuery } from '@/service/console'
import { resolveNextDocumentStatus } from '@/service/console/document-status'
import {
  getDocumentStatusSequenceKey,
  resolveOptimisticDocumentStatus,
} from '@/service/console/policies/datasets'
import {
  getLatestOptimisticSequence,
  getOptimisticSequenceVersion,
  isLatestOptimisticSequence,
  subscribeOptimisticSequence,
} from '@/service/optimistic-sequence'

export type DocumentStatusAction = 'enable' | 'disable' | 'archive' | 'un_archive'

type UseDocumentStatusMutationOptions = {
  datasetId: string
  documentId: string
  currentStatus: DocumentStatusFields
}

/** Coordinates per-document optimistic status mutations with newer shared batch or sibling projections. */
export function useDocumentStatusMutation({
  datasetId,
  documentId,
  currentStatus,
}: UseDocumentStatusMutationOptions) {
  // The optimistic ledger is mutable and only publishes a version, which React Compiler cannot relate
  // to the reads below.
  'use no memo'
  const queryClient = useQueryClient()
  const sequenceKey =
    datasetId && documentId ? getDocumentStatusSequenceKey(datasetId, documentId) : ''
  useSyncExternalStore(
    useCallback(
      (onStoreChange) => subscribeOptimisticSequence(queryClient, sequenceKey, onStoreChange),
      [queryClient, sequenceKey],
    ),
    () => getOptimisticSequenceVersion(queryClient, sequenceKey),
    () => getOptimisticSequenceVersion(queryClient, sequenceKey),
  )

  const [localMutation, setLocalMutation] = useState<{
    token: symbol
    datasetId: string
    documentId: string
    action: DocumentStatusAction
    sequence: number | undefined
  } | null>(null)
  const pendingMutationRef = useRef<{
    token: symbol
    datasetId: string
    documentId: string
    sequence: number | undefined
  } | null>(null)

  const {
    mutateAsync: changeDocumentStatus,
    isPending: isChangingStatus,
    variables: statusVariables,
  } = useMutation(
    consoleQuery.datasets.byDatasetId.documents.status.byAction.batch.patch.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  const isLatestLocalSequence = useCallback(
    (sequence: number | undefined) =>
      sequence === undefined ||
      (Boolean(sequenceKey) && isLatestOptimisticSequence(queryClient, sequenceKey, sequence)),
    [queryClient, sequenceKey],
  )

  const hasActiveLocalMutation =
    Boolean(datasetId && documentId) &&
    isChangingStatus &&
    localMutation?.datasetId === datasetId &&
    localMutation?.documentId === documentId &&
    statusVariables?.params.dataset_id === datasetId &&
    statusVariables?.query?.document_id?.includes(documentId)
  const hasLatestLocalMutation =
    hasActiveLocalMutation && isLatestLocalSequence(localMutation.sequence)

  const optimisticStatus = hasLatestLocalMutation
    ? resolveNextDocumentStatus(currentStatus, localMutation.action)
    : resolveOptimisticDocumentStatus(queryClient, datasetId, documentId, currentStatus)

  const isLocalStatusMutationPending = useCallback(() => {
    const pending = pendingMutationRef.current
    if (
      pending?.datasetId === datasetId &&
      pending.documentId === documentId &&
      isLatestLocalSequence(pending.sequence)
    )
      return true
    return hasLatestLocalMutation
  }, [datasetId, documentId, hasLatestLocalMutation, isLatestLocalSequence])

  const mutateDocumentStatus = useCallback(
    async (action: DocumentStatusAction) => {
      const token = Symbol('document-status-mutation')
      const request = changeDocumentStatus({
        params: { dataset_id: datasetId, action },
        query: { document_id: [documentId] },
      })
      const sequence = sequenceKey
        ? getLatestOptimisticSequence(queryClient, sequenceKey)
        : undefined
      const nextPending = { token, datasetId, documentId, sequence }
      pendingMutationRef.current = nextPending
      setLocalMutation({ ...nextPending, action })
      try {
        return await request
      } finally {
        if (pendingMutationRef.current?.token === token) pendingMutationRef.current = null
        setLocalMutation((current) => (current?.token === token ? null : current))
      }
    },
    [changeDocumentStatus, datasetId, documentId, queryClient, sequenceKey],
  )

  return {
    optimisticStatus,
    isLocalStatusMutationPending,
    mutateDocumentStatus,
  }
}
