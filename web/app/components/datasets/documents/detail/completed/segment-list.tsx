import type {
  ChildChunkResponse,
  SegmentResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import type { Ref } from 'react'
import { Checkbox, CheckboxSkeleton } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import Empty from './common/empty'
import SegmentCard from './segment-card'
import { SegmentCardSkeleton } from './segment-card/skeleton'
import { useSegmentListContext } from './segment-list-context'
import { SegmentListRow } from './segment-list-row'

type ISegmentListProps = {
  isLoading: boolean
  isPlaceholderData?: boolean
  items: SegmentResponse[]
  onClick: (detail: SegmentResponse, isEditMode?: boolean) => void
  onChangeSwitch: (enabled: boolean, segId?: string) => Promise<void>
  onDelete: (segId: string) => Promise<void>
  onDeleteChildChunk: (sgId: string, childChunkId: string) => Promise<void>
  handleAddNewChildChunk: (parentChunkId: string) => void
  onClickSlice: (childChunk: ChildChunkResponse) => void
  archived?: boolean
  embeddingAvailable: boolean
  onClearFilter: () => void
}

const SegmentList = ({
  ref,
  isLoading,
  isPlaceholderData,
  items,
  onClick: onClickCard,
  onChangeSwitch,
  onDelete,
  onDeleteChildChunk,
  handleAddNewChildChunk,
  onClickSlice,
  archived,
  embeddingAvailable,
  onClearFilter,
}: ISegmentListProps & {
  ref: Ref<HTMLDivElement>
}) => {
  const { t } = useTranslation(['datasetDocuments'])
  const currSegment = useSegmentListContext((s) => s.currSegment)
  const currChildChunk = useSegmentListContext((s) => s.currChildChunk)

  // Loading skeleton; an empty result kept from the previous search says nothing about the next one
  if (isLoading || (isPlaceholderData && items.length === 0)) return <SegmentListSkeleton />
  // Search result is empty
  if (items.length === 0) {
    return (
      <div className="h-full ps-6">
        <Empty onClearFilter={onClearFilter} />
      </div>
    )
  }
  return (
    <div
      ref={ref}
      aria-busy={isPlaceholderData || undefined}
      className={cn(
        'flex grow flex-col overflow-y-auto',
        isPlaceholderData && 'opacity-60 transition-opacity',
      )}
    >
      {items.map((segItem) => {
        const isLast = items[items.length - 1]!.id === segItem.id
        const segmentFocused = currSegment?.showModal && currSegment.segInfo?.id === segItem.id
        const childChunkFocused =
          currChildChunk?.showModal && currChildChunk.childChunkInfo?.segment_id === segItem.id
        const segmentIndexFocused = segmentFocused || (!currSegment && childChunkFocused)
        const segmentContentFocused = segmentFocused || childChunkFocused
        return (
          <SegmentListRow
            key={segItem.id}
            isLast={isLast}
            checkbox={
              <Checkbox
                className="mt-3.5 shrink-0"
                value={segItem.id}
                aria-label={`${t(($) => $['segment.chunk'], { ns: 'datasetDocuments' })} ${segItem.position}`}
              />
            }
          >
            <SegmentCard
              detail={segItem}
              onClick={() => onClickCard(segItem, true)}
              onChangeSwitch={onChangeSwitch}
              onClickEdit={() => onClickCard(segItem, true)}
              onDelete={onDelete}
              onDeleteChildChunk={onDeleteChildChunk}
              handleAddNewChildChunk={handleAddNewChildChunk}
              onClickSlice={onClickSlice}
              loading={false}
              archived={archived}
              embeddingAvailable={embeddingAvailable}
              focused={{
                segmentIndex: segmentIndexFocused,
                segmentContent: segmentContentFocused,
              }}
            />
          </SegmentListRow>
        )
      })}
    </div>
  )
}

SegmentList.displayName = 'SegmentList'

const SKELETON_ROW_COUNT = 10

function SegmentListSkeleton() {
  const { t } = useTranslation(['common'])

  return (
    <div
      role="status"
      aria-label={t(($) => $.loading, { ns: 'common' })}
      className="relative z-10 flex grow flex-col overflow-y-hidden"
    >
      <div className="absolute inset-s-0 top-0 z-20 size-full bg-dataset-chunk-list-mask-bg" />
      {Array.from({ length: SKELETON_ROW_COUNT }, (_, index) => (
        <SegmentListRow
          key={index}
          checkbox={<CheckboxSkeleton className="mt-3.5" />}
          isLast={index === SKELETON_ROW_COUNT - 1}
        >
          <SegmentCardSkeleton />
        </SegmentListRow>
      ))}
    </div>
  )
}

export default SegmentList
