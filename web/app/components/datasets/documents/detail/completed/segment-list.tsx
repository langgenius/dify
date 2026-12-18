import type {
  ChildChunkResponse,
  SegmentResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import type { Ref } from 'react'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import { Separator } from '@langgenius/dify-ui/separator'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { ChunkingMode } from '@/models/datasets'
import { useDocumentContext } from '../context'
import Empty from './common/empty'
import SegmentCard from './segment-card'
import { useSegmentListContext } from './segment-list-context'
import GeneralListSkeleton from './skeleton/general-list-skeleton'
import ParagraphListSkeleton from './skeleton/paragraph-list-skeleton'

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
  const docForm = useDocumentContext((s) => s.docForm)
  const parentMode = useDocumentContext((s) => s.parentMode)
  const currSegment = useSegmentListContext((s) => s.currSegment)
  const currChildChunk = useSegmentListContext((s) => s.currChildChunk)

  const Skeleton = useMemo(() => {
    return docForm === ChunkingMode.parentChild && parentMode === 'paragraph'
      ? ParagraphListSkeleton
      : GeneralListSkeleton
  }, [docForm, parentMode])

  // Loading skeleton; an empty result kept from the previous search says nothing about the next one
  if (isLoading || (isPlaceholderData && items.length === 0)) return <Skeleton />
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
          <div key={segItem.id} className="flex items-start gap-x-2">
            <Checkbox
              key={`${segItem.id}-checkbox`}
              className="mt-3.5 shrink-0"
              value={segItem.id}
              aria-label={`${t(($) => $['segment.chunk'], { ns: 'datasetDocuments' })} ${segItem.position}`}
            />
            <div className="min-w-0 grow">
              <SegmentCard
                key={`${segItem.id}-card`}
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
              {!isLast && (
                <div className="w-full px-3">
                  <Separator
                    decorative
                    orientation="horizontal"
                    className="my-1 h-[0.5px] bg-divider-subtle"
                  />
                </div>
              )}
            </div>
          </div>
        )
      })}
    </div>
  )
}

SegmentList.displayName = 'SegmentList'

export default SegmentList
