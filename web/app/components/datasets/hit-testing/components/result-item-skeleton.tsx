import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { MarkdownSkeleton } from '@/app/components/base/markdown'

type ResultItemSkeletonProps = {
  isExternal: boolean
}

export function ResultItemSkeleton({ isExternal }: ResultItemSkeletonProps) {
  return (
    <div className="rounded-xl bg-chat-bubble-bg pt-3">
      <div className="flex h-5 items-center justify-between px-3">
        <SkeletonText className="w-40 system-xs-medium" />
        <Skeleton className="h-5 w-16 rounded-md" />
      </div>
      <div className="mt-1 px-3">
        {isExternal ? (
          <>
            <SkeletonText className="w-full body-md-regular" />
            <SkeletonText className="w-2/3 body-md-regular" />
          </>
        ) : (
          <MarkdownSkeleton>
            <SkeletonText className="w-full" />
            <SkeletonText className="w-2/3" />
          </MarkdownSkeleton>
        )}
      </div>
      <div className="mt-3 flex h-10 items-center border-t border-divider-subtle ps-3 pe-2">
        <SkeletonText className="w-32 text-[13px]" />
      </div>
    </div>
  )
}
