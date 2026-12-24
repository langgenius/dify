import { Skeleton, SkeletonText } from '..'
import { describeVisual } from '../../../test-utils/visual-test'
import { PaginationSkeleton } from '../../pagination'

const TYPOGRAPHY = ['system-xs-regular', 'body-md-regular', 'title-3xl-semi-bold'] as const

describeVisual('skeleton', {
  matrix: {
    width: 320,
    padding: 16,
    render: () => (
      <div className="flex flex-col gap-4">
        <div className="flex items-center gap-3">
          <Skeleton className="size-10 rounded-[10px]" />
          <Skeleton className="size-10 rounded-full" />
          <Skeleton className="h-8 w-20 rounded-lg" />
        </div>
        {TYPOGRAPHY.map((className) => (
          <div key={className} className="grid grid-cols-2 gap-3 text-text-secondary">
            <span className={className}>Knowledge</span>
            <SkeletonText className={className} />
          </div>
        ))}
      </div>
    ),
  },
  pagination: {
    width: 720,
    padding: 0,
    render: () => <PaginationSkeleton />,
  },
})
