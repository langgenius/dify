import type { UseQueryResult } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'

/** What a list shows in place of its table: loading, a load error to retry, or that it is empty. */
export function AccountTableStatus({
  query,
  errorMessage,
  emptyMessage,
}: {
  query: Pick<UseQueryResult, 'isPending' | 'isError' | 'refetch'>
  errorMessage: ReactNode
  /** Given only once the list is known to be empty. */
  emptyMessage?: string
}) {
  const { t } = useTranslation(['common'])
  return (
    <>
      {query.isPending && (
        <div className="h-18 animate-pulse rounded-lg bg-background-section" aria-busy="true" />
      )}
      {query.isError && (
        <div role="alert" className="flex flex-wrap items-center justify-center gap-2 py-4">
          {errorMessage}
          <Button onClick={() => void query.refetch()}>{t(($) => $['operation.retry'])}</Button>
        </div>
      )}
      {emptyMessage && (
        <div className="flex h-18 items-center justify-center rounded-lg bg-background-section system-sm-medium text-text-primary">
          {emptyMessage}
        </div>
      )}
    </>
  )
}

/** A bordered table as tall as its rows, up to a limit; past it the rows scroll under the header. */
export function AccountTable({
  caption,
  columns,
  minWidthClassName,
  busy,
  fullHeight = false,
  children,
}: {
  caption: string
  /** The header cells. */
  columns: ReactNode
  minWidthClassName: string
  busy?: boolean
  /** Keeps the height at the limit, so what follows stays put while the rows change. */
  fullHeight?: boolean
  children: ReactNode
}) {
  return (
    <div
      className={cn(
        'max-h-[min(26.5rem,60svh)] scroll-pt-9 overflow-auto rounded-lg border border-divider-regular bg-components-panel-bg',
        fullHeight && 'h-106',
      )}
    >
      <table
        className={cn(
          'w-full table-fixed system-xs-regular text-text-secondary',
          minWidthClassName,
        )}
        aria-busy={busy}
      >
        <caption className="sr-only">{caption}</caption>
        <thead className="sticky top-0 z-10 h-9 bg-components-panel-bg system-xs-medium text-text-tertiary">
          <tr>{columns}</tr>
        </thead>
        {children}
      </table>
    </div>
  )
}
