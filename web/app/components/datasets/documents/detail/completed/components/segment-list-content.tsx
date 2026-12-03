'use client'
import type {
  ChildChunkResponse,
  SegmentResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import type { FC } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import ChildSegmentList from '../child-segment-list'
import SegmentCard from '../segment-card'
import SegmentList from '../segment-list'

type FullDocModeContentProps = {
  segments: SegmentResponse[]
  childSegments: ChildChunkResponse[]
  isLoadingSegmentList: boolean
  isLoadingChildSegmentList: boolean
  isPlaceholderChildSegmentList?: boolean
  currSegmentId?: string
  onClickCard: (detail: SegmentResponse, isEditMode?: boolean) => void
  onDeleteChildChunk: (segmentId: string, childChunkId: string) => Promise<void>
  handleInputChange: (value: string) => void
  handleAddNewChildChunk: (parentChunkId: string) => void
  onClickSlice: (detail: ChildChunkResponse) => void
  archived?: boolean
  childChunkTotal: number
  inputValue: string
  onClearFilter: () => void
}

export const FullDocModeContent: FC<FullDocModeContentProps> = ({
  segments,
  childSegments,
  isLoadingSegmentList,
  isLoadingChildSegmentList,
  isPlaceholderChildSegmentList,
  currSegmentId,
  onClickCard,
  onDeleteChildChunk,
  handleInputChange,
  handleAddNewChildChunk,
  onClickSlice,
  archived,
  childChunkTotal,
  inputValue,
  onClearFilter,
}) => {
  const firstSegment = segments[0]

  return (
    <div
      className={cn(
        'flex grow flex-col overflow-x-hidden',
        isLoadingSegmentList || isLoadingChildSegmentList ? 'overflow-y-hidden' : 'overflow-y-auto',
      )}
    >
      <SegmentCard
        detail={firstSegment}
        onClick={() => onClickCard(firstSegment!)}
        loading={isLoadingSegmentList}
        focused={{
          segmentIndex: currSegmentId === firstSegment?.id,
          segmentContent: currSegmentId === firstSegment?.id,
        }}
      />
      <ChildSegmentList
        parentChunkId={firstSegment?.id ?? ''}
        onDelete={onDeleteChildChunk}
        childChunks={childSegments}
        handleInputChange={handleInputChange}
        handleAddNewChildChunk={handleAddNewChildChunk}
        onClickSlice={onClickSlice}
        enabled={!archived}
        total={childChunkTotal}
        inputValue={inputValue}
        onClearFilter={onClearFilter}
        isLoading={isLoadingSegmentList || isLoadingChildSegmentList}
        isPlaceholderData={isPlaceholderChildSegmentList}
      />
    </div>
  )
}

type GeneralModeContentProps = {
  segmentListRef: React.RefObject<HTMLDivElement | null>
  embeddingAvailable: boolean
  isLoadingSegmentList: boolean
  isPlaceholderSegmentList?: boolean
  segments: SegmentResponse[]
  onChangeSwitch: (enable: boolean, segId?: string) => Promise<void>
  onDelete: (segId?: string) => Promise<void>
  onClickCard: (detail: SegmentResponse, isEditMode?: boolean) => void
  archived?: boolean
  onDeleteChildChunk: (segmentId: string, childChunkId: string) => Promise<void>
  handleAddNewChildChunk: (parentChunkId: string) => void
  onClickSlice: (detail: ChildChunkResponse) => void
  onClearFilter: () => void
}

export const GeneralModeContent: FC<GeneralModeContentProps> = ({
  segmentListRef,
  embeddingAvailable,
  isLoadingSegmentList,
  isPlaceholderSegmentList,
  segments,
  onChangeSwitch,
  onDelete,
  onClickCard,
  archived,
  onDeleteChildChunk,
  handleAddNewChildChunk,
  onClickSlice,
  onClearFilter,
}) => {
  return (
    <SegmentList
      ref={segmentListRef}
      embeddingAvailable={embeddingAvailable}
      isLoading={isLoadingSegmentList}
      isPlaceholderData={isPlaceholderSegmentList}
      items={segments}
      onChangeSwitch={onChangeSwitch}
      onDelete={onDelete}
      onClick={onClickCard}
      archived={archived}
      onDeleteChildChunk={onDeleteChildChunk}
      handleAddNewChildChunk={handleAddNewChildChunk}
      onClickSlice={onClickSlice}
      onClearFilter={onClearFilter}
    />
  )
}
