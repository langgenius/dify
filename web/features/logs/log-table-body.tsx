import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { Suspense } from 'react'
import { SkeletonContainer, SkeletonRectangle, SkeletonRow } from '@/app/components/base/skeleton'

type LogTableBodyProps = {
  columns: number
  isPending: boolean
  isEmpty: boolean
  isPlaceholderData?: boolean
  empty: ReactNode
  children: ReactNode
}

export function LogTableBody({
  columns,
  isPending,
  isEmpty,
  isPlaceholderData,
  empty,
  children,
}: LogTableBodyProps) {
  // Keep previous rows while refetching, but an old empty result says nothing about the new query.
  const showSkeleton = isPending || (isPlaceholderData && isEmpty)
  const skeleton = <LogListSkeleton columns={columns} />

  return (
    <tbody
      aria-busy={isPlaceholderData || undefined}
      className={cn(
        'system-sm-regular text-text-secondary',
        isPlaceholderData && !isEmpty && 'opacity-60 transition-opacity',
      )}
    >
      <Suspense fallback={skeleton}>
        {showSkeleton ? (
          skeleton
        ) : isEmpty ? (
          <tr>
            <td colSpan={columns}>
              <div className="sticky start-0 flex min-h-28 max-w-[100cqi] items-center justify-center py-4 wrap-anywhere text-text-tertiary lg:min-h-80">
                {empty}
              </div>
            </td>
          </tr>
        ) : (
          children
        )}
      </Suspense>
    </tbody>
  )
}

function LogListSkeleton({ columns }: { columns: number }) {
  return (
    <tr aria-busy="true">
      <td colSpan={columns}>
        <SkeletonContainer className="gap-3">
          {Array.from({ length: 5 }, (_, index) => (
            <SkeletonRow key={index} className="h-12 gap-8 px-3">
              <SkeletonRectangle className="h-4 flex-1" />
              <SkeletonRectangle className="h-4 flex-1" />
              <SkeletonRectangle className="h-4 w-24" />
            </SkeletonRow>
          ))}
        </SkeletonContainer>
      </td>
    </tr>
  )
}
