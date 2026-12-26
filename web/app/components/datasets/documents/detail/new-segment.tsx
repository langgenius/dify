import type { FileEntity } from '@/app/components/datasets/common/image-uploader/types'
import type { SegmentUpdater } from '@/models/datasets'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Separator } from '@langgenius/dify-ui/separator'
import { SheetClose, SheetTitle } from '@langgenius/dify-ui/sheet'
import { useMutation } from '@tanstack/react-query'
import { memo, useCallback, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useParams } from 'react-router'
import ImageUploaderInChunk from '@/app/components/datasets/common/image-uploader/image-uploader-in-chunk'
import { toast } from '@/app/notifications'
import { useDatasetDetailContextWithSelector } from '@/context/dataset-detail'
import { ChunkingMode, IndexingType } from '@/models/datasets'
import { consoleQuery } from '@/service/console'
import { formatNumber } from '@/utils/format'
import { ActionButtons } from './completed/common/action-buttons'
import AddAnother from './completed/common/add-another'
import ChunkContent from './completed/common/chunk-content'
import Dot from './completed/common/dot'
import Keywords from './completed/common/keywords'
import { SegmentIndexTag } from './completed/common/segment-index-tag'
import { useSegmentListContext } from './completed/segment-list-context'

type NewSegmentModalProps = {
  onCancel: () => void
  docForm: ChunkingMode
  onSave: () => void
  viewNewlyAddedChunk: () => void
}

const NewSegmentModal = ({
  onCancel,
  docForm,
  onSave,
  viewNewlyAddedChunk,
}: NewSegmentModalProps) => {
  const editorRef = useRef<HTMLDivElement>(null)
  const { t } = useTranslation(['common', 'datasetDocuments'])
  const [question, setQuestion] = useState('')
  const [answer, setAnswer] = useState('')
  const [attachments, setAttachments] = useState<FileEntity[]>([])
  const { datasetId = '', documentId = '' } = useParams<{ datasetId: string; documentId: string }>()
  const [keywords, setKeywords] = useState<string[]>([])
  const [loading, setLoading] = useState(false)
  const [addAnother, setAddAnother] = useState(true)
  const fullScreen = useSegmentListContext((s) => s.fullScreen)
  const toggleFullScreen = useSegmentListContext((s) => s.toggleFullScreen)
  const indexingTechnique = useDatasetDetailContextWithSelector(
    (s) => s.dataset?.indexing_technique,
  )
  const [imageUploaderKey, setImageUploaderKey] = useState(() => Date.now())

  const handleCancel = useCallback(
    (actionType: 'esc' | 'add' = 'esc') => {
      if (actionType === 'esc' || !addAnother) onCancel()
    },
    [onCancel, addAnother],
  )

  const onAttachmentsChange = useCallback((attachments: FileEntity[]) => {
    setAttachments(attachments)
  }, [])

  const { mutateAsync: addSegment } = useMutation(
    consoleQuery.datasets.byDatasetId.documents.byDocumentId.segment.post.mutationOptions(),
  )

  const handleSave = useCallback(async () => {
    const params: SegmentUpdater = { content: '', attachment_ids: [] }
    if (docForm === ChunkingMode.qa) {
      if (!question.trim()) {
        return toast.error(t(($) => $['segment.questionEmpty'], { ns: 'datasetDocuments' }))
      }
      if (!answer.trim()) {
        return toast.error(t(($) => $['segment.answerEmpty'], { ns: 'datasetDocuments' }))
      }

      params.content = question
      params.answer = answer
    } else {
      if (!question.trim()) {
        return toast.error(t(($) => $['segment.contentEmpty'], { ns: 'datasetDocuments' }))
      }

      params.content = question
    }

    if (keywords?.length) params.keywords = keywords

    if (attachments.length)
      params.attachment_ids = attachments
        .filter((item) => Boolean(item.uploadedId))
        .map((item) => item.uploadedId!)

    setLoading(true)
    await addSegment(
      { params: { dataset_id: datasetId, document_id: documentId }, body: params },
      {
        onSuccess() {
          const toastId = `segment-added:${datasetId}:${documentId}`
          toast.success(
            t(($) => $['segment.chunkAdded'], { ns: 'datasetDocuments' }),
            {
              id: toastId,
              actionProps: {
                children: t(($) => $['operation.view'], { ns: 'common' }),
                variant: 'secondary-accent',
                onClick: () => {
                  toast.dismiss(toastId)
                  viewNewlyAddedChunk()
                },
              },
            },
          )
          handleCancel('add')
          setQuestion('')
          setAnswer('')
          setAttachments([])
          setImageUploaderKey(Date.now())
          setKeywords([])
          onSave()
        },
        onSettled() {
          setLoading(false)
        },
      },
    )
  }, [
    docForm,
    keywords,
    addSegment,
    datasetId,
    documentId,
    question,
    answer,
    attachments,
    t,
    handleCancel,
    onSave,
    viewNewlyAddedChunk,
  ])

  const count = docForm === ChunkingMode.qa ? question.length + answer.length : question.length
  const wordCountText = `${formatNumber(count)} ${t(($) => $['segment.characters'], { ns: 'datasetDocuments', count })}`

  const isECOIndexing = indexingTechnique === IndexingType.ECONOMICAL

  return (
    <div ref={editorRef} className="flex min-h-0 flex-1 flex-col">
      <div
        className={cn(
          'flex shrink-0 items-center justify-between',
          fullScreen ? 'border-b border-divider-subtle py-3 ps-6 pe-4' : 'ps-4 pe-3 pt-3',
        )}
      >
        <div className="flex flex-col">
          <SheetTitle>{t(($) => $['segment.addChunk'], { ns: 'datasetDocuments' })}</SheetTitle>
          <div className="flex items-center gap-x-2">
            <SegmentIndexTag label={t(($) => $['segment.newChunk'], { ns: 'datasetDocuments' })} />
            <Dot />
            <span className="system-xs-medium text-text-tertiary">{wordCountText}</span>
          </div>
        </div>
        <div className="flex items-center">
          {fullScreen && (
            <>
              <AddAnother className="me-3" checked={addAnother} onCheckedChange={setAddAnother} />
              <ActionButtons
                target={editorRef}
                handleCancel={handleCancel.bind(null, 'esc')}
                handleSave={handleSave}
                loading={loading}
                actionType="add"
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
            'min-h-0 overflow-hidden break-all whitespace-pre-line',
            fullScreen ? 'w-1/2' : 'flex-1',
          )}
        >
          <ChunkContent
            docForm={docForm}
            question={question}
            answer={answer}
            onQuestionChange={(question) => setQuestion(question)}
            onAnswerChange={(answer) => setAnswer(answer)}
            isEditMode={true}
          />
        </div>
        <div
          className={cn('flex shrink-0 flex-col', fullScreen ? 'w-80 gap-y-2' : 'w-full gap-y-1')}
        >
          <ImageUploaderInChunk
            key={imageUploaderKey}
            value={attachments}
            onChange={onAttachmentsChange}
          />
          {isECOIndexing && (
            <Keywords
              className={fullScreen ? 'w-1/5' : ''}
              actionType="add"
              keywords={keywords}
              isEditMode={true}
              onKeywordsChange={(keywords) => setKeywords(keywords)}
            />
          )}
        </div>
      </div>
      {!fullScreen && (
        <div className="flex shrink-0 items-center justify-between border-t border-t-divider-subtle p-4 pt-3">
          <AddAnother checked={addAnother} onCheckedChange={setAddAnother} />
          <ActionButtons
            target={editorRef}
            handleCancel={handleCancel.bind(null, 'esc')}
            handleSave={handleSave}
            loading={loading}
            actionType="add"
          />
        </div>
      )}
    </div>
  )
}

export default memo(NewSegmentModal)
