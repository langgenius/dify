import type {
  ChildChunkResponse,
  SegmentResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import type { FileEntity } from '@/app/components/datasets/common/image-uploader/types'
import type { ChunkingMode } from '@/models/datasets'
import { Sheet, SheetContent } from '@langgenius/dify-ui/sheet'
import { useCallback, useState } from 'react'
import NewSegment from '@/app/components/datasets/documents/detail/new-segment'
import ChildSegmentDetail from '../child-segment-detail'
import NewChildSegment from '../new-child-segment'
import { SegmentDetail } from '../segment-detail'

type DrawerGroupProps = {
  currSegment: {
    segInfo?: SegmentResponse
    showModal: boolean
    isEditMode?: boolean
  }
  onCloseSegmentDetail: () => void
  onSegmentDetailOpenChangeComplete: (open: boolean) => void
  onUpdateSegment: (
    segmentId: string,
    question: string,
    answer: string,
    keywords: string[],
    attachments: FileEntity[],
    summary?: string,
    needRegenerate?: boolean,
  ) => Promise<void>
  showNewSegmentModal: boolean
  onCloseNewSegmentModal: () => void
  onSaveNewSegment: () => void
  viewNewlyAddedChunk: () => void
  currChildChunk: {
    childChunkInfo?: ChildChunkResponse
    showModal: boolean
  }
  currChunkId: string
  onCloseChildSegmentDetail: () => void
  onChildSegmentDetailOpenChangeComplete: (open: boolean) => void
  onUpdateChildChunk: (segmentId: string, childChunkId: string, content: string) => Promise<void>
  showNewChildSegmentModal: boolean
  onCloseNewChildChunkModal: () => void
  onSaveNewChildChunk: (newChildChunk?: ChildChunkResponse) => void
  viewNewlyAddedChildChunk: () => void
  docForm: ChunkingMode
}

export function DrawerGroup({
  currSegment,
  onCloseSegmentDetail,
  onSegmentDetailOpenChangeComplete,
  onUpdateSegment,
  showNewSegmentModal,
  onCloseNewSegmentModal,
  onSaveNewSegment,
  viewNewlyAddedChunk,
  currChildChunk,
  currChunkId,
  onCloseChildSegmentDetail,
  onChildSegmentDetailOpenChangeComplete,
  onUpdateChildChunk,
  showNewChildSegmentModal,
  onCloseNewChildChunkModal,
  onSaveNewChildChunk,
  viewNewlyAddedChildChunk,
  docForm,
}: DrawerGroupProps) {
  const [fullScreen, setFullScreen] = useState(false)
  const toggleFullScreen = useCallback(() => {
    setFullScreen((prev) => !prev)
  }, [])
  const isAnyDrawerOpen =
    currSegment.showModal ||
    currChildChunk.showModal ||
    showNewSegmentModal ||
    showNewChildSegmentModal

  const handleSegmentDetailOpenChangeComplete = useCallback(
    (open: boolean) => {
      onSegmentDetailOpenChangeComplete(open)
      if (!open && !isAnyDrawerOpen) setFullScreen(false)
    },
    [isAnyDrawerOpen, onSegmentDetailOpenChangeComplete],
  )

  const handleChildSegmentDetailOpenChangeComplete = useCallback(
    (open: boolean) => {
      onChildSegmentDetailOpenChangeComplete(open)
      if (!open && !isAnyDrawerOpen) setFullScreen(false)
    },
    [isAnyDrawerOpen, onChildSegmentDetailOpenChangeComplete],
  )

  const handleNewChunkOpenChangeComplete = useCallback(
    (open: boolean) => {
      if (!open && !isAnyDrawerOpen) setFullScreen(false)
    },
    [isAnyDrawerOpen],
  )

  return (
    <>
      <Sheet
        open={currSegment.showModal}
        modal={false}
        disablePointerDismissal
        onOpenChange={(nextOpen) => {
          if (!nextOpen) onCloseSegmentDetail()
        }}
        onOpenChangeComplete={handleSegmentDetailOpenChangeComplete}
      >
        <SheetContent className={fullScreen ? 'w-full' : 'w-142'}>
          <SegmentDetail
            key={currSegment.segInfo?.id}
            segInfo={currSegment.segInfo ?? { id: '' }}
            docForm={docForm}
            isEditMode={currSegment.isEditMode}
            fullScreen={fullScreen}
            onToggleFullScreen={toggleFullScreen}
            onUpdate={onUpdateSegment}
            onCancel={onCloseSegmentDetail}
          />
        </SheetContent>
      </Sheet>

      <Sheet
        open={showNewSegmentModal}
        modal
        onOpenChange={(nextOpen) => {
          if (!nextOpen) onCloseNewSegmentModal()
        }}
        onOpenChangeComplete={handleNewChunkOpenChangeComplete}
      >
        <SheetContent className={fullScreen ? 'w-full' : 'w-142'}>
          <NewSegment
            docForm={docForm}
            fullScreen={fullScreen}
            onToggleFullScreen={toggleFullScreen}
            onCancel={onCloseNewSegmentModal}
            onSave={onSaveNewSegment}
            viewNewlyAddedChunk={viewNewlyAddedChunk}
          />
        </SheetContent>
      </Sheet>

      <Sheet
        open={currChildChunk.showModal}
        modal={false}
        disablePointerDismissal
        onOpenChange={(nextOpen) => {
          if (!nextOpen) onCloseChildSegmentDetail()
        }}
        onOpenChangeComplete={handleChildSegmentDetailOpenChangeComplete}
      >
        <SheetContent className={fullScreen ? 'w-full' : 'w-142'}>
          <ChildSegmentDetail
            key={currChildChunk.childChunkInfo?.id}
            chunkId={currChunkId}
            childChunkInfo={currChildChunk.childChunkInfo ?? { id: '' }}
            docForm={docForm}
            fullScreen={fullScreen}
            onToggleFullScreen={toggleFullScreen}
            onUpdate={onUpdateChildChunk}
            onCancel={onCloseChildSegmentDetail}
          />
        </SheetContent>
      </Sheet>

      <Sheet
        open={showNewChildSegmentModal}
        modal
        onOpenChange={(nextOpen) => {
          if (!nextOpen) onCloseNewChildChunkModal()
        }}
        onOpenChangeComplete={handleNewChunkOpenChangeComplete}
      >
        <SheetContent className={fullScreen ? 'w-full' : 'w-142'}>
          <NewChildSegment
            chunkId={currChunkId}
            fullScreen={fullScreen}
            onToggleFullScreen={toggleFullScreen}
            onCancel={onCloseNewChildChunkModal}
            onSave={onSaveNewChildChunk}
            viewNewlyAddedChildChunk={viewNewlyAddedChildChunk}
          />
        </SheetContent>
      </Sheet>
    </>
  )
}
