import { cn } from '@langgenius/dify-ui/cn'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'

/** Stands in for sidebar links until it is known which ones to show, so that no link moves. */
export function NavLinkSkeleton({
  count = 5,
  expand = true,
}: {
  count?: number
  expand?: boolean
}) {
  return Array.from({ length: count }, (_, index) => (
    <div
      key={index}
      className={cn('flex h-8 items-center', expand ? 'ps-3 pe-1' : 'w-8 justify-center')}
    >
      <div className="flex size-5 items-center justify-center">
        <Skeleton className="size-4.5 rounded-md" />
      </div>
      {expand && <SkeletonText className="ms-2 w-24 system-sm-medium" />}
    </div>
  ))
}
