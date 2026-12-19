import type { ChildChunkResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { EventEmitter, EventEmitterValue } from '@/context/event-emitter'
import type { ChunkingMode } from '@/models/datasets'
import { cn } from '@langgenius/dify-ui/cn'
import { DrawerTitle } from '@langgenius/dify-ui/drawer'
import { Separator } from '@langgenius/dify-ui/separator'
import { memo, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useEventEmitterContextContext } from '@/context/event-emitter'
import { formatNumber } from '@/utils/format'
import { formatTime } from '@/utils/time'
import { useDocumentContext } from '../context'
import { ActionButtons } from './common/action-buttons'
import ChunkContent from './common/chunk-content'
import Dot from './common/dot'
import { SegmentIndexTag } from './common/segment-index-tag'
import { useSegmentListContext } from './segment-list-context'

type IChildSegmentDetailProps = {
  chunkId: string
  childChunkInfo?: Partial<ChildChunkResponse> & { id: string }
  onUpdate: (segmentId: string, childChunkId: string, content: string) => void
  onCancel: () => void
  docForm: ChunkingMode
}

function ChildSegmentLoadingUpdates({
  eventEmitter,
  onLoadingChange,
}: {
  eventEmitter: EventEmitter<EventEmitterValue>
  onLoadingChange: (loading: boolean) => void
}) {
  eventEmitter.useSubscription((event) => {
    if (event === 'update-child-segment') onLoadingChange(true)
    if (event === 'update-child-segment-done') onLoadingChange(false)
  })

  return null
}

/**
 * Show all the contents of the segment
 */
const ChildSegmentDetail = ({
  chunkId,
  childChunkInfo,
  onUpdate,
  onCancel,
  docForm,
}: IChildSegmentDetailProps) => {
  const editorRef = useRef<HTMLDivElement>(null)
  const { t } = useTranslation(['common', 'datasetDocuments'])
  const canEdit = useDocumentContext((s) => s.canEdit)
  const [content, setContent] = useState(childChunkInfo?.content || '')
  const { eventEmitter } = useEventEmitterContextContext()
  const [loading, setLoading] = useState(false)
  const fullScreen = useSegmentListContext((s) => s.fullScreen)
  const toggleFullScreen = useSegmentListContext((s) => s.toggleFullScreen)

  const handleCancel = () => {
    onCancel()
  }

  const handleSave = () => {
    onUpdate(chunkId, childChunkInfo?.id || '', content)
  }

  const wordCountText = useMemo(() => {
    const count = content.length
    return `${formatNumber(count)} ${t(($) => $['segment.characters'], { ns: 'datasetDocuments', count })}`
  }, [content.length, t])

  const EditTimeText = useMemo(() => {
    const timeText = formatTime({
      date: (childChunkInfo?.updated_at ?? 0) * 1000,
      dateFormat: `${t(($) => $['segment.dateTimeFormat'], { ns: 'datasetDocuments' })}`,
    })
    return `${t(($) => $['segment.editedAt'], { ns: 'datasetDocuments' })} ${timeText}`
  }, [childChunkInfo?.updated_at, t])

  return (
    <div ref={editorRef} className="flex h-full flex-col">
      {eventEmitter && (
        <ChildSegmentLoadingUpdates eventEmitter={eventEmitter} onLoadingChange={setLoading} />
      )}
      <div
        className={cn(
          'flex items-center justify-between',
          fullScreen ? 'border border-divider-subtle py-3 ps-6 pe-4' : 'ps-4 pe-3 pt-3',
        )}
      >
        <div className="flex flex-col">
          <DrawerTitle className="system-xl-semibold text-text-primary">
            {t(($) => $[canEdit ? 'segment.editChildChunk' : 'segment.chunkDetail'], {
              ns: 'datasetDocuments',
            })}
          </DrawerTitle>
          <div className="flex items-center gap-x-2">
            <SegmentIndexTag
              positionId={childChunkInfo?.position || ''}
              labelPrefix={t(($) => $['segment.childChunk'], { ns: 'datasetDocuments' }) as string}
            />
            <Dot />
            <span className="system-xs-medium text-text-tertiary">{wordCountText}</span>
            <Dot />
            <span className="system-xs-medium text-text-tertiary">{EditTimeText}</span>
          </div>
        </div>
        <div className="flex items-center">
          {canEdit && fullScreen && (
            <>
              <ActionButtons
                target={editorRef}
                handleCancel={handleCancel}
                handleSave={handleSave}
                loading={loading}
                isChildChunk={true}
              />
              <Separator orientation="vertical" className="ms-4 me-2 h-3.5" />
            </>
          )}
          <button
            type="button"
            aria-label={t(($) => $[fullScreen ? 'operation.zoomOut' : 'operation.zoomIn'], {
              ns: 'common',
            })}
            className="me-1 flex size-8 items-center justify-center border-none bg-transparent p-1.5"
            onClick={toggleFullScreen}
          >
            {fullScreen ? (
              <span
                aria-hidden="true"
                className="i-ri-collapse-diagonal-line size-4 text-text-tertiary"
              />
            ) : (
              <span
                aria-hidden="true"
                className="i-ri-expand-diagonal-line size-4 text-text-tertiary"
              />
            )}
          </button>
          <button
            type="button"
            aria-label={t(($) => $['operation.close'], { ns: 'common' })}
            className="flex size-8 items-center justify-center border-none bg-transparent p-1.5"
            onClick={onCancel}
          >
            <span aria-hidden="true" className="i-ri-close-line size-4 text-text-tertiary" />
          </button>
        </div>
      </div>
      <div
        className={cn(
          'flex h-0 w-full grow',
          fullScreen ? 'flex-row justify-center px-6 pt-6' : 'px-4 py-3',
        )}
      >
        <div
          className={cn(
            'h-full break-all whitespace-pre-line',
            canEdit ? 'overflow-hidden' : 'overflow-y-auto',
            fullScreen ? 'w-1/2' : 'w-full',
          )}
        >
          <ChunkContent
            docForm={docForm}
            question={content}
            onQuestionChange={(content) => setContent(content)}
            isEditMode={canEdit}
          />
        </div>
      </div>
      {canEdit && !fullScreen && (
        <div className="flex items-center justify-end border-t border-t-divider-subtle p-4 pt-3">
          <ActionButtons
            target={editorRef}
            handleCancel={handleCancel}
            handleSave={handleSave}
            loading={loading}
            isChildChunk={true}
          />
        </div>
      )}
    </div>
  )
}

export default memo(ChildSegmentDetail)
