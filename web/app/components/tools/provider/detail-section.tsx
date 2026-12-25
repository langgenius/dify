import type { ReactNode } from 'react'
import { LoadError } from '@/app/components/base/load-error'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'

type DetailSectionProps = {
  children: ReactNode
  query: {
    isFetching: boolean
    isLoadingError: boolean
    isPending: boolean
    refetch: () => Promise<unknown>
  }
}

/** The lower part of a provider's detail, or the state of the query it needs. */
export function DetailSection({ children, query }: DetailSectionProps) {
  return (
    <div className="flex min-h-0 flex-1 flex-col pt-3">
      {query.isPending ? (
        <div className="flex h-50">
          <LoadingPlaceholder className="h-full" />
        </div>
      ) : query.isLoadingError ? (
        <LoadError isRetrying={query.isFetching} onRetry={() => void query.refetch()} />
      ) : (
        children
      )}
    </div>
  )
}

export function DetailList({ children }: { children: ReactNode }) {
  return <div className="mt-1 flex-1 overflow-y-auto overscroll-contain py-2">{children}</div>
}
