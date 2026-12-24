import type { ChildChunkResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { SegmentUpdater } from '@/models/datasets'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Separator } from '@langgenius/dify-ui/separator'
import { SheetClose, SheetTitle } from '@langgenius/dify-ui/sheet'
import { useMutation } from '@tanstack/react-query'
import { memo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useParams } from 'react-router'
import { toast } from '@/app/notifications'
import { ChunkingMode } from '@/models/datasets'
import { consoleQuery } from '@/service/console'
import { formatNumber } from '@/utils/format'
import { useDocumentContext } from '../context'
import { ActionButtons } from './common/action-buttons'
import AddAnother from './common/add-another'
import ChunkContent from './common/chunk-content'
import Dot from './common/dot'
import { SegmentIndexTag } from './common/segment-index-tag'
import { useSegmentListContext } from './segment-list-context'

type NewChildSegmentModalProps = {
  chunkId: string
  onCancel: () => void
  onSave: (ChildChunk?: ChildChunkResponse) => void
  viewNewlyAddedChildChunk?: () => void
}

const NewChildSegmentModal = ({
  chunkId,
  onCancel,
  onSave,
  viewNewlyAddedChildChunk,
}: NewChildSegmentModalProps) => {
  const editorRef = useRef<HTMLDivElement>(null)
  const { t } = useTranslation(['common', 'datasetDocuments'])
  const [content, setContent] = useState('')
  const { datasetId = '', documentId = '' } = useParams<{ datasetId: string; documentId: string }>()
  const [loading, setLoading] = useState(false)
  const [addAnother, setAddAnother] = useState(true)
  const fullScreen = useSegmentListContext((s) => s.fullScreen)
  const toggleFullScreen = useSegmentListContext((s) => s.toggleFullScreen)
  const parentMode = useDocumentContext((s) => s.parentMode)

  const isFullDocMode = parentMode === 'full-doc'

  const handleCancel = (actionType: 'esc' | 'add' = 'esc') => {
    if (actionType === 'esc' || !addAnother) onCancel()
  }

  const { mutateAsync: addChildSegment } = useMutation(
    consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.bySegmentId.childChunks.post.mutationOptions(),
  )

  const handleSave = async () => {
    const params: SegmentUpdater = { content: '' }

    if (!content.trim())
      return toast.error(t(($) => $['segment.contentEmpty'], { ns: 'datasetDocuments' }))

    params.content = content

    setLoading(true)
    await addChildSegment(
      {
        params: { dataset_id: datasetId, document_id: documentId, segment_id: chunkId },
        body: params,
      },
      {
        onSuccess(res) {
          const toastId = `child-segment-added:${datasetId}:${documentId}`
          toast.success(
            t(($) => $['segment.childChunkAdded'], { ns: 'datasetDocuments' }),
            {
              id: toastId,
              actionProps:
                isFullDocMode && viewNewlyAddedChildChunk
                  ? {
                      children: t(($) => $['operation.view'], { ns: 'common' }),
                      variant: 'secondary-accent',
                      onClick: () => {
                        toast.dismiss(toastId)
                        viewNewlyAddedChildChunk()
                      },
                    }
                  : undefined,
            },
          )
          handleCancel('add')
          setContent('')
          if (isFullDocMode) {
            onSave()
          } else {
            onSave(res.data)
          }
        },
        onSettled() {
          setLoading(false)
        },
      },
    )
  }

  const count = content.length
  const wordCountText = `${formatNumber(count)} ${t(($) => $['segment.characters'], { ns: 'datasetDocuments', count })}`

  return (
    <div ref={editorRef} className="flex min-h-0 flex-1 flex-col">
      <div
        className={cn(
          'flex shrink-0 items-center justify-between',
          fullScreen ? 'border-b border-divider-subtle py-3 ps-6 pe-4' : 'ps-4 pe-3 pt-3',
        )}
      >
        <div className="flex flex-col">
          <SheetTitle>
            {t(($) => $['segment.addChildChunk'], { ns: 'datasetDocuments' })}
          </SheetTitle>
          <div className="flex items-center gap-x-2">
            <SegmentIndexTag
              label={t(($) => $['segment.newChildChunk'], { ns: 'datasetDocuments' }) as string}
            />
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
                isChildChunk={true}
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
          'flex min-h-0 w-full flex-1',
          fullScreen ? 'flex-row justify-center px-6 pt-6' : 'px-4 py-3',
        )}
      >
        <div
          className={cn(
            'h-full min-h-0 overflow-hidden break-all whitespace-pre-line',
            fullScreen ? 'w-1/2' : 'w-full',
          )}
        >
          <ChunkContent
            docForm={ChunkingMode.parentChild}
            question={content}
            onQuestionChange={(content) => setContent(content)}
            isEditMode={true}
          />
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
            isChildChunk={true}
          />
        </div>
      )}
    </div>
  )
}

export default memo(NewChildSegmentModal)
