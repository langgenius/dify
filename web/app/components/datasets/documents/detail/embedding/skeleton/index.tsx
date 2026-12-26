import { SegmentCardSkeleton } from '../../completed/segment-card/skeleton'
import { SegmentSeparator } from '../../completed/segment-list-row'

const CARD_COUNT = 5

export function EmbeddingSkeleton() {
  return (
    <div className="relative z-10 flex grow flex-col overflow-y-hidden">
      <div className="absolute inset-s-0 top-0 z-20 size-full bg-dataset-chunk-list-mask-bg" />
      {Array.from({ length: CARD_COUNT }, (_, index) => (
        <div key={index} className="w-full px-11">
          <SegmentCardSkeleton />
          {index < CARD_COUNT - 1 && <SegmentSeparator />}
        </div>
      ))}
    </div>
  )
}
