import { SkeletonRectangle } from '@/app/components/base/skeleton'

type DatasetCardSkeletonProps = {
  count?: number
}

const DatasetCardSkeleton = ({ count = 6 }: DatasetCardSkeletonProps) => (
  <>
    {Array.from({ length: count }, (_, index) => (
      <li
        key={index}
        className="flex h-41.5 flex-col rounded-xl border-[0.5px] border-components-card-border bg-components-card-bg shadow-xs shadow-shadow-shadow-3"
      >
        <div className="flex items-center gap-3 px-4 pt-4 pb-2">
          <SkeletonRectangle className="my-0 size-10 shrink-0 rounded-[10px] opacity-20" />
          <div className="flex min-w-0 flex-1 flex-col gap-1.5">
            <SkeletonRectangle className="my-0 h-3 w-36 max-w-full rounded-md opacity-20" />
            <SkeletonRectangle className="my-0 h-2 w-24 max-w-full rounded-md opacity-12" />
          </div>
        </div>
        <div className="flex min-h-10 flex-col gap-2 px-4 py-2">
          <SkeletonRectangle className="my-0 h-2 w-full rounded-md opacity-12" />
          <SkeletonRectangle className="my-0 h-2 w-3/4 rounded-md opacity-10" />
        </div>
        <div className="flex h-6.5 items-start gap-1 px-4">
          <SkeletonRectangle className="my-0 h-5 w-16 rounded-md opacity-12" />
        </div>
        <div className="mt-auto flex h-8 items-center gap-3 px-4 pb-2">
          <SkeletonRectangle className="my-0 h-3 w-8 rounded-md opacity-12" />
          <SkeletonRectangle className="my-0 h-3 w-8 rounded-md opacity-12" />
          <SkeletonRectangle className="my-0 h-3 w-28 rounded-md opacity-10" />
        </div>
      </li>
    ))}
  </>
)

export default DatasetCardSkeleton
