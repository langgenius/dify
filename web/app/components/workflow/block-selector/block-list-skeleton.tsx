import { cn } from '@langgenius/dify-ui/cn'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useTranslation } from 'react-i18next'

type BlockListSkeletonProps = {
  rows: number
  className?: string
}

export function BlockListSkeleton({ rows, className }: BlockListSkeletonProps) {
  const { t } = useTranslation(['common'])

  return (
    <div
      role="status"
      aria-label={t(($) => $.loading, { ns: 'common' })}
      className={cn('max-w-full p-1', className)}
    >
      {Array.from({ length: rows }, (_, index) => (
        <div key={index} className="flex h-8 items-center gap-2 ps-3 pe-2">
          <Skeleton className="size-5 rounded-md" />
          <SkeletonText className="w-32 text-sm" />
        </div>
      ))}
    </div>
  )
}
