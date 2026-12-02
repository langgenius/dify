import type { FC } from 'react'
import type { IndexingType } from '../../../create/step-two'
import type { RETRIEVE_METHOD } from '@/types/app'
import { useQuery } from '@tanstack/react-query'
import * as React from 'react'
import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { useDocumentContext } from '../context'
import ProgressBar from './components/progress-bar'
import RuleDetail from './components/rule-detail'
import SegmentProgress from './components/segment-progress'
import StatusHeader from './components/status-header'
import {
  useEmbeddingStatus,
  usePauseIndexing,
  useResumeIndexing,
} from './hooks/use-embedding-status'
import EmbeddingSkeleton from './skeleton'

type EmbeddingDetailProps = {
  datasetId?: string
  documentId?: string
  indexingType?: IndexingType
  retrievalMethod?: RETRIEVE_METHOD
  detailUpdate: VoidFunction
}
const EmbeddingDetail: FC<EmbeddingDetailProps> = ({
  datasetId: dstId,
  documentId: docId,
  detailUpdate,
  indexingType,
  retrievalMethod,
}) => {
  const { t } = useTranslation(['common'])
  const contextDatasetId = useDocumentContext((s) => s.datasetId)
  const contextDocumentId = useDocumentContext((s) => s.documentId)
  const datasetId = dstId ?? contextDatasetId
  const documentId = docId ?? contextDocumentId
  const {
    data: indexingStatus,
    isEmbedding,
    isCompleted,
    isPaused,
    isError,
    percent,
    resetStatus,
    invalidate,
  } = useEmbeddingStatus({
    datasetId,
    documentId,
    onComplete: detailUpdate,
  })
  const { data: ruleDetail } = useQuery(
    consoleQuery.datasets.processRule.get.queryOptions({
      input: { query: { document_id: documentId } },
      enabled: !!documentId,
    }),
  )
  const handleSuccess = useCallback(() => {
    toast.success(t(($) => $['actionMsg.modifiedSuccessfully'], { ns: 'common' }))
  }, [t])
  const handleError = useCallback(
    (error: unknown) => {
      toast.error(
        getErrorMessage(error) ?? t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
      )
    },
    [t],
  )
  const pauseMutation = usePauseIndexing({
    meta: { errorToast: false },
    datasetId,
    documentId,
    onSuccess: () => {
      handleSuccess()
      resetStatus()
    },
    onError: handleError,
  })
  const resumeMutation = useResumeIndexing({
    meta: { errorToast: false },
    datasetId,
    documentId,
    onSuccess: () => {
      handleSuccess()
      invalidate()
      detailUpdate()
    },
    onError: handleError,
  })
  const handlePause = useCallback(() => {
    pauseMutation.mutate()
  }, [pauseMutation])
  const handleResume = useCallback(() => {
    resumeMutation.mutate()
  }, [resumeMutation])
  return (
    <>
      <div className="flex flex-col gap-y-2 px-16 py-12">
        <StatusHeader
          isEmbedding={isEmbedding}
          isCompleted={isCompleted}
          isPaused={isPaused}
          isError={isError}
          onPause={handlePause}
          onResume={handleResume}
          isPauseLoading={pauseMutation.isPending}
          isResumeLoading={resumeMutation.isPending}
        />
        <ProgressBar
          percent={percent}
          isEmbedding={isEmbedding}
          isCompleted={isCompleted}
          isPaused={isPaused}
          isError={isError}
        />
        <SegmentProgress
          completedSegments={indexingStatus?.completed_segments ?? undefined}
          totalSegments={indexingStatus?.total_segments ?? undefined}
          percent={percent}
        />
        <RuleDetail
          sourceData={ruleDetail}
          indexingType={indexingType}
          retrievalMethod={retrievalMethod}
        />
      </div>
      <EmbeddingSkeleton />
    </>
  )
}
export default React.memo(EmbeddingDetail)
