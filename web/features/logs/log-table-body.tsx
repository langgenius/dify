import type { ReactNode } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import { APP_PAGE_LIMIT } from '@/config'
import { LogTableSkeletonRow } from './log-table'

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

  return (
    <Suspense fallback={<LogTableBodySkeleton columns={columns} />}>
      {showSkeleton ? (
        <LogTableBodySkeleton columns={columns} />
      ) : (
        <tbody
          aria-busy={isPlaceholderData || undefined}
          className={cn(
            'system-sm-regular text-text-secondary',
            isPlaceholderData && 'opacity-60 transition-opacity',
          )}
        >
          {isEmpty && !isError ? (
            <tr>
              <td colSpan={columns}>
                <div className="sticky inset-s-0 flex min-h-28 max-w-[100cqi] items-center justify-center py-4 wrap-anywhere text-text-tertiary lg:min-h-80">
                  {empty}
                </div>
              </td>
            </tr>
          ) : (
            children
          )}
          {isError && <LogLoadError columns={columns} onRetry={onRetry} />}
        </tbody>
      )}
    </Suspense>
  )
}

function LogLoadError({ columns, onRetry }: { columns: number; onRetry: () => void }) {
  const { t } = useTranslation(['appLog', 'common'])
  return (
    <tr className="h-20 border-b border-divider-subtle">
      <td colSpan={columns}>
        <div className="sticky inset-s-0 flex max-w-[100cqi] items-center justify-center gap-2 px-3 text-text-tertiary">
          <span role="alert">{t(($) => $.loadFailed)}</span>
          <Button variant="secondary" size="sm" onClick={onRetry}>
            {t(($) => $['operation.retry'], { ns: 'common' })}
          </Button>
        </div>
      </td>
    </tr>
  )
}

function LogTableBodySkeleton({ columns }: { columns: number }) {
  return (
    <tbody aria-busy="true">
      {Array.from({ length: APP_PAGE_LIMIT }, (_, index) => (
        <LogTableSkeletonRow key={index} columns={columns} />
      ))}
    </tbody>
  )
}
