'use client'
import type {
  ChildChunkResponse,
  SegmentResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import type { FileEntity } from '@/app/components/datasets/common/image-uploader/types'
import type { ChunkingMode } from '@/models/datasets'
import NewSegment from '@/app/components/datasets/documents/detail/new-segment'
import ChildSegmentDetail from '../child-segment-detail'
import { DocumentDetailDrawer } from '../common/full-screen-drawer'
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
      <DocumentDetailDrawer
        open={currSegment.showModal}
        fullScreen={fullScreen}
        onClose={onCloseSegmentDetail}
        onOpenChangeComplete={onSegmentDetailOpenChangeComplete}
      >
        <SegmentDetail
          key={currSegment.segInfo?.id}
          segInfo={currSegment.segInfo ?? { id: '' }}
          docForm={docForm}
          isEditMode={currSegment.isEditMode}
          onUpdate={onUpdateSegment}
          onCancel={onCloseSegmentDetail}
        />
      </DocumentDetailDrawer>

      <DocumentDetailDrawer
        open={showNewSegmentModal}
        fullScreen={fullScreen}
        onClose={onCloseNewSegmentModal}
        onOpenChangeComplete={onNewChunkOpenChangeComplete}
        modal
      >
        <NewSegment
          docForm={docForm}
          onCancel={onCloseNewSegmentModal}
          onSave={onSaveNewSegment}
          viewNewlyAddedChunk={viewNewlyAddedChunk}
        />
      </DocumentDetailDrawer>

      <DocumentDetailDrawer
        open={currChildChunk.showModal}
        fullScreen={fullScreen}
        onClose={onCloseChildSegmentDetail}
        onOpenChangeComplete={onChildSegmentDetailOpenChangeComplete}
      >
        <ChildSegmentDetail
          key={currChildChunk.childChunkInfo?.id}
          chunkId={currChunkId}
          childChunkInfo={currChildChunk.childChunkInfo ?? { id: '' }}
          docForm={docForm}
          onUpdate={onUpdateChildChunk}
          onCancel={onCloseChildSegmentDetail}
        />
      </DocumentDetailDrawer>

      <DocumentDetailDrawer
        open={showNewChildSegmentModal}
        fullScreen={fullScreen}
        onClose={onCloseNewChildChunkModal}
        onOpenChangeComplete={onNewChunkOpenChangeComplete}
        modal
      >
        <NewChildSegment
          chunkId={currChunkId}
          onCancel={onCloseNewChildChunkModal}
          onSave={onSaveNewChildChunk}
          viewNewlyAddedChildChunk={viewNewlyAddedChildChunk}
        />
      </DocumentDetailDrawer>
    </>
  )
}
