import type { SegmentResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { FileEntity } from '@/app/components/datasets/common/image-uploader/types'
import type { EventEmitter, EventEmitterValue } from '@/context/event-emitter'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Separator } from '@langgenius/dify-ui/separator'
import { SheetClose, SheetTitle } from '@langgenius/dify-ui/sheet'
import { useCallback, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { v4 as uuid4 } from 'uuid'
import ImageUploaderInChunk from '@/app/components/datasets/common/image-uploader/image-uploader-in-chunk'
import { useDatasetDetailContextWithSelector } from '@/context/dataset-detail'
import { useEventEmitterContextContext } from '@/context/event-emitter'
import { ChunkingMode, IndexingType } from '@/models/datasets'
import { formatNumber } from '@/utils/format'
import { useDocumentContext } from '../context'
import { ActionButtons } from './common/action-buttons'
import ChunkContent from './common/chunk-content'
import Dot from './common/dot'
import Keywords from './common/keywords'
import RegenerationModal from './common/regeneration-modal'
import { SegmentIndexTag } from './common/segment-index-tag'
import SummaryText from './common/summary-text'
import { useSegmentListContext } from './segment-list-context'

type ISegmentDetailProps = {
  segInfo?: Partial<SegmentResponse> & { id: string }
  onUpdate: (
    segmentId: string,
    q: string,
    a: string,
    k: string[],
    attachments: FileEntity[],
    summary?: string,
    needRegenerate?: boolean,
  ) => void
  onCancel: () => void
  isEditMode?: boolean
  docForm: ChunkingMode
}

function SegmentLoadingUpdates({
  eventEmitter,
  onLoadingChange,
}: {
  eventEmitter: EventEmitter<EventEmitterValue>
  onLoadingChange: (loading: boolean) => void
}) {
  eventEmitter.useSubscription((event) => {
    if (event === 'update-segment') onLoadingChange(true)
    if (event === 'update-segment-done') onLoadingChange(false)
  })

  return null
}

export function SegmentDetail({
  segInfo,
  onUpdate,
  onCancel,
  isEditMode: requestedEditMode,
  docForm,
}: ISegmentDetailProps) {
  const editorRef = useRef<HTMLDivElement>(null)
  const { t } = useTranslation(['common', 'datasetDocuments'])
  const canEdit = useDocumentContext((s) => s.canEdit)
  const isEditMode = requestedEditMode && canEdit
  const [question, setQuestion] = useState(segInfo?.content || '')
  const [answer, setAnswer] = useState(segInfo?.answer || '')
  const [summary, setSummary] = useState(segInfo?.summary || '')
  const [attachments, setAttachments] = useState<FileEntity[]>(() => {
    return (
      segInfo?.attachments?.map((item) => ({
        id: uuid4(),
        name: item.name,
        size: item.size,
        // An unknown MIME type is empty, as in File.type.
        mimeType: item.mime_type ?? '',
        extension: item.extension,
        sourceUrl: item.source_url,
        uploadedId: item.id,
        progress: 100,
      })) || []
    )
  })
  const [keywords, setKeywords] = useState<string[]>(segInfo?.keywords || [])
  const { eventEmitter } = useEventEmitterContextContext()
  const [loading, setLoading] = useState(false)
  const [showRegenerationModal, setShowRegenerationModal] = useState(false)
  const fullScreen = useSegmentListContext((s) => s.fullScreen)
  const toggleFullScreen = useSegmentListContext((s) => s.toggleFullScreen)
  const parentMode = useDocumentContext((s) => s.parentMode)
  const indexingTechnique = useDatasetDetailContextWithSelector(
    (s) => s.dataset?.indexing_technique,
  )
  const runtimeMode = useDatasetDetailContextWithSelector((s) => s.dataset?.runtime_mode)

  const handleCancel = useCallback(() => {
    onCancel()
  }, [onCancel])

  const handleSave = useCallback(() => {
    onUpdate(segInfo?.id || '', question, answer, keywords, attachments, summary, false)
  }, [onUpdate, segInfo?.id, question, answer, keywords, attachments, summary])

  const handleRegeneration = useCallback(() => {
    setShowRegenerationModal(true)
  }, [])

  const onCancelRegeneration = useCallback(() => {
    setShowRegenerationModal(false)
  }, [])

  const onCloseAfterRegeneration = useCallback(() => {
    setShowRegenerationModal(false)
    onCancel()
  }, [onCancel])

  const onConfirmRegeneration = useCallback(() => {
    onUpdate(segInfo?.id || '', question, answer, keywords, attachments, summary, true)
  }, [onUpdate, segInfo?.id, question, answer, keywords, attachments, summary])

  const onAttachmentsChange = useCallback((attachments: FileEntity[]) => {
    setAttachments(attachments)
  }, [])

  const wordCountText = useMemo(() => {
    const contentLength =
      docForm === ChunkingMode.qa ? question.length + answer.length : question.length
    const total = formatNumber(isEditMode ? contentLength : (segInfo!.word_count as number))
    const count = isEditMode ? contentLength : (segInfo!.word_count as number)
    return `${total} ${t(($) => $['segment.characters'], { ns: 'datasetDocuments', count })}`
  }, [isEditMode, question.length, answer.length, docForm, segInfo, t])

  const isFullDocMode = docForm === ChunkingMode.parentChild && parentMode === 'full-doc'
  const titleText = isEditMode
    ? t(($) => $['segment.editChunk'], { ns: 'datasetDocuments' })
    : t(($) => $['segment.chunkDetail'], { ns: 'datasetDocuments' })
  const labelPrefix =
    docForm === ChunkingMode.parentChild
      ? t(($) => $['segment.parentChunk'], { ns: 'datasetDocuments' })
      : t(($) => $['segment.chunk'], { ns: 'datasetDocuments' })
  const isECOIndexing = indexingTechnique === IndexingType.ECONOMICAL

  return (
    <div ref={editorRef} className="flex min-h-0 flex-1 flex-col">
      {eventEmitter && (
        <SegmentLoadingUpdates eventEmitter={eventEmitter} onLoadingChange={setLoading} />
      )}
      <div
        className={cn(
          'flex shrink-0 items-center justify-between',
          fullScreen ? 'border-b border-divider-subtle py-3 ps-6 pe-4' : 'ps-4 pe-3 pt-3',
        )}
      >
        <div className="flex flex-col">
          <SheetTitle>{titleText}</SheetTitle>
          <div className="flex items-center gap-x-2">
            <SegmentIndexTag
              positionId={segInfo?.position || ''}
              label={isFullDocMode ? labelPrefix : ''}
              labelPrefix={labelPrefix}
            />
            <Dot />
            <span className="system-xs-medium text-text-tertiary">{wordCountText}</span>
          </div>
        </div>
        <div className="flex items-center">
          {isEditMode && fullScreen && (
            <>
              <ActionButtons
                target={editorRef}
                handleCancel={handleCancel}
                handleRegeneration={handleRegeneration}
                handleSave={handleSave}
                loading={loading}
                showRegenerationButton={runtimeMode === 'general'}
              />
              <Separator orientation="vertical" className="ms-4 me-2 h-3.5" />
            </>
          )}
          <IconButton
            aria-label={t(($) => $[fullScreen ? 'operation.zoomOut' : 'operation.zoomIn'], {
              ns: 'common',
            })}
            size="lg"
            className="me-1"
            onClick={toggleFullScreen}
          >
            <span
              aria-hidden="true"
              className={cn(
                'size-4',
                fullScreen ? 'i-ri-collapse-diagonal-line' : 'i-ri-expand-diagonal-line',
              )}
            />
          </IconButton>
          <SheetClose
            render={
              <IconButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} size="lg">
                <span aria-hidden="true" className="i-ri-close-line size-4" />
              </IconButton>
            }
          />
        </div>
      </div>
      <div
        className={cn(
          'flex min-h-0 flex-1',
          fullScreen
            ? 'w-full flex-row justify-center gap-x-8 px-6 pt-6'
            : 'flex-col gap-y-1 px-4 py-3',
        )}
      >
        <div
          className={cn(
            isEditMode
              ? 'overflow-hidden break-all whitespace-pre-line'
              : 'overflow-y-auto overscroll-contain',
            fullScreen ? 'min-h-0 w-1/2' : 'min-h-0 flex-1',
          )}
        >
          <ChunkContent
            docForm={docForm}
            question={isEditMode ? question : segInfo?.sign_content || segInfo?.content || ''}
            answer={answer}
            onQuestionChange={(question) => setQuestion(question)}
            onAnswerChange={(answer) => setAnswer(answer)}
            isEditMode={isEditMode}
          />
        </div>

        <div
          className={cn('flex shrink-0 flex-col', fullScreen ? 'w-80 gap-y-2' : 'w-full gap-y-1')}
        >
          <ImageUploaderInChunk
            disabled={!isEditMode}
            value={attachments}
            onChange={onAttachmentsChange}
          />
          <SummaryText
            value={summary}
            onChange={(summary) => setSummary(summary)}
            disabled={!isEditMode}
          />
          {isECOIndexing && (
            <Keywords
              className="w-full"
              actionType={isEditMode ? 'edit' : 'view'}
              segInfo={segInfo}
              keywords={keywords}
              isEditMode={isEditMode}
              onKeywordsChange={(keywords) => setKeywords(keywords)}
            />
          )}
        </div>
      </div>
      {isEditMode && !fullScreen && (
        <div className="flex shrink-0 items-center justify-end border-t border-t-divider-subtle p-4 pt-3">
          <ActionButtons
            target={editorRef}
            handleCancel={handleCancel}
            handleRegeneration={handleRegeneration}
            handleSave={handleSave}
            loading={loading}
            showRegenerationButton={runtimeMode === 'general'}
          />
        </div>
      )}
      {isEditMode && showRegenerationModal && (
        <RegenerationModal
          isShow={showRegenerationModal}
          onConfirm={onConfirmRegeneration}
          onCancel={onCancelRegeneration}
          onClose={onCloseAfterRegeneration}
        />
      )}
    </div>
  )
}
