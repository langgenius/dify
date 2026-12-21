'use client'
import type {
  ChildChunkResponse,
  SegmentResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import type { FileEntity } from '@/app/components/datasets/common/image-uploader/types'
import type { ChunkingMode } from '@/models/datasets'
import { Sheet, SheetContent } from '@langgenius/dify-ui/sheet'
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
  onNewChunkOpenChangeComplete: (open: boolean) => void
  onUpdateChildChunk: (segmentId: string, childChunkId: string, content: string) => Promise<void>
  showNewChildSegmentModal: boolean
  onCloseNewChildChunkModal: () => void
  onSaveNewChildChunk: (newChildChunk?: ChildChunkResponse) => void
  viewNewlyAddedChildChunk: () => void
  fullScreen: boolean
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
  onNewChunkOpenChangeComplete,
  onUpdateChildChunk,
  showNewChildSegmentModal,
  onCloseNewChildChunkModal,
  onSaveNewChildChunk,
  viewNewlyAddedChildChunk,
  fullScreen,
  docForm,
}: DrawerGroupProps) {
  return (
    <>
      <Sheet
        open={currSegment.showModal}
        modal={false}
        disablePointerDismissal
        onOpenChange={(nextOpen) => {
          if (!nextOpen) onCloseSegmentDetail()
        }}
        onOpenChangeComplete={onSegmentDetailOpenChangeComplete}
      >
        <SheetContent className={fullScreen ? 'w-full' : 'w-142'}>
          <SegmentDetail
            key={currSegment.segInfo?.id}
            segInfo={currSegment.segInfo ?? { id: '' }}
            docForm={docForm}
            isEditMode={currSegment.isEditMode}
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
        onOpenChangeComplete={onNewChunkOpenChangeComplete}
      >
        <SheetContent className={fullScreen ? 'w-full' : 'w-142'}>
          <NewSegment
            docForm={docForm}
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
        onOpenChangeComplete={onChildSegmentDetailOpenChangeComplete}
      >
        <SheetContent className={fullScreen ? 'w-full' : 'w-142'}>
          <ChildSegmentDetail
            key={currChildChunk.childChunkInfo?.id}
            chunkId={currChunkId}
            childChunkInfo={currChildChunk.childChunkInfo ?? { id: '' }}
            docForm={docForm}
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
        onOpenChangeComplete={onNewChunkOpenChangeComplete}
      >
        <SheetContent className={fullScreen ? 'w-full' : 'w-142'}>
          <NewChildSegment
            chunkId={currChunkId}
            onCancel={onCloseNewChildChunkModal}
            onSave={onSaveNewChildChunk}
            viewNewlyAddedChildChunk={viewNewlyAddedChildChunk}
          />
        </SheetContent>
      </Sheet>
    </>
  )
}
