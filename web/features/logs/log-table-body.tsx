import type { ReactNode } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import { SkeletonContainer, SkeletonRectangle, SkeletonRow } from '@/app/components/base/skeleton'

type LogTableBodyProps = {
  columns: number
  isPending: boolean
  isEmpty: boolean
  isPlaceholderData?: boolean
  isError?: boolean
  onRetry: () => void
  empty: ReactNode
  children: ReactNode
}

export function LogTableBody({
  columns,
  isPending,
  isEmpty,
  isError,
  isPlaceholderData,
  onRetry,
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
        ) : isEmpty && !isError ? (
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
        {isError && <LogLoadError columns={columns} onRetry={onRetry} />}
      </Suspense>
    </tbody>
  )
}

function LogLoadError({ columns, onRetry }: { columns: number; onRetry: () => void }) {
  const { t } = useTranslation(['appLog', 'common'])
  return (
    <tr className="h-20 border-b border-divider-subtle">
      <td colSpan={columns}>
        <div className="sticky start-0 flex max-w-[100cqi] items-center justify-center gap-2 px-3 text-text-tertiary">
          <span role="alert">{t(($) => $.loadFailed)}</span>
          <Button variant="secondary" size="small" onClick={onRetry}>
            {t(($) => $['operation.retry'], { ns: 'common' })}
          </Button>
        </div>
      </td>
    </tr>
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
