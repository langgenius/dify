import type { IndexingType } from '@/models/datasets'
import type { RETRIEVE_METHOD } from '@/types/app'
import { useQuery } from '@tanstack/react-query'
import { memo } from 'react'
import { consoleQuery } from '@/service/console'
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
import { EmbeddingSkeleton } from './skeleton'

type EmbeddingDetailProps = {
  datasetId?: string
  documentId?: string
  indexingType?: IndexingType
  retrievalMethod?: RETRIEVE_METHOD
  detailUpdate: VoidFunction
}
const EmbeddingDetail = ({
  datasetId: dstId,
  documentId: docId,
  detailUpdate,
  indexingType,
  retrievalMethod,
}: EmbeddingDetailProps) => {
  const { datasetId: contextDatasetId, documentId: contextDocumentId } = useDocumentContext()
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
  const pauseMutation = usePauseIndexing({
    datasetId,
    documentId,
    onSuccess: () => {
      resetStatus()
    },
  })
  const resumeMutation = useResumeIndexing({
    datasetId,
    documentId,
    onSuccess: () => {
      invalidate()
      detailUpdate()
    },
  })
  const handlePause = () => {
    pauseMutation.mutate()
  }
  const handleResume = () => {
    resumeMutation.mutate()
  }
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
      {!isPaused && !isError && <EmbeddingSkeleton />}
    </>
  )
}
export default memo(EmbeddingDetail)
