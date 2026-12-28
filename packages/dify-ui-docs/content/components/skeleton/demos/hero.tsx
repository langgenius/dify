import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'

export function SkeletonHeroDemo() {
  return (
    <div role="status" aria-label="Loading" className="flex w-full max-w-72 items-center gap-3">
      <Skeleton className="size-10 rounded-full" />
      <div className="min-w-0 flex-1">
        <SkeletonText className="w-3/4 system-md-semibold" />
        <SkeletonText className="w-1/2 system-xs-regular" />
      </div>
    </div>
  )
}
