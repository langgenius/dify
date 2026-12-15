import type { TooltipChangeEventDetails } from '@langgenius/dify-ui/tooltip'
import type { AriaAttributes, ReactElement, ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaCorner,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useLayoutEffect, useRef } from 'react'
import { logDetailTriggerProps, logDetailTriggerSelector } from './log-table-utils'

type LogTableProps = {
  label: string
  className: string
  pagination: { page: number; limit: number } | undefined
  children: ReactNode
}

export function LogTable({ label, className, pagination, children }: LogTableProps) {
  const viewportRef = useRef<HTMLDivElement>(null)
  const { page, limit } = pagination ?? {}

  // Follow the displayed page so placeholder rows stay put while the next page loads.
  useLayoutEffect(() => {
    if (page == null || limit == null) return
    if (viewportRef.current) viewportRef.current.scrollTop = 0
  }, [page, limit])

  return (
    <ScrollArea className="h-full min-w-0 overflow-hidden">
      <ScrollAreaViewport
        ref={viewportRef}
        role="region"
        aria-label={label}
        className="@container scroll-pt-7 overscroll-x-contain"
      >
        <ScrollAreaContent>
          <table className={cn('w-full table-fixed border-collapse', className)}>{children}</table>
        </ScrollAreaContent>
      </ScrollAreaViewport>
      <ScrollAreaScrollbar>
        <ScrollAreaThumb />
      </ScrollAreaScrollbar>
      <ScrollAreaScrollbar orientation="horizontal">
        <ScrollAreaThumb />
      </ScrollAreaScrollbar>
      <ScrollAreaCorner />
    </ScrollArea>
  )
}

export function LogTableHead({ children }: { children: ReactNode }) {
  return (
    <thead className="sticky top-0 z-1 bg-components-panel-bg system-xs-medium-uppercase text-text-tertiary">
      <tr className="h-7 *:bg-background-section-burn [&>:first-child]:rounded-s-lg [&>:last-child]:rounded-e-lg">
        {children}
      </tr>
    </thead>
  )
}

export function LogCellPlaceholder() {
  return (
    <span translate="no" className="text-text-quaternary">
      N/A
    </span>
  )
}

export function LogRateCell({ rate }: { rate?: number | null }) {
  return (
    <td className="tabular-nums">
      {rate == null ? <LogCellPlaceholder /> : `${Math.round(rate * 100)}%`}
    </td>
  )
}

export function LogColumnHeader({
  children,
  ...props
}: { children: string } & Pick<AriaAttributes, 'aria-sort'>) {
  return (
    <th scope="col" className="py-1.5 ps-3" {...props}>
      <LogCellText value={children} />
    </th>
  )
}

// Measure on demand so column resizing never leaves a stale overflow flag.
function showOnlyWhenTruncated(open: boolean, details: TooltipChangeEventDetails) {
  const { trigger } = details
  if (open && trigger && trigger.scrollWidth <= trigger.clientWidth) details.cancel()
}

type LogCellTextProps = {
  value?: string | number | null
  className?: string
}

export function LogCellText({ value, className }: LogCellTextProps) {
  if (value == null || value === '') return <LogCellPlaceholder />
  if (typeof value === 'number')
    return className ? <span className={className}>{value}</span> : value

  return (
    <Tooltip onOpenChange={showOnlyWhenTruncated}>
      <TooltipTrigger
        render={<span className={cn('block min-w-0 truncate', className)}>{value}</span>}
      />
      <TooltipContent>
        <div className="max-h-[50dvh] overflow-y-auto wrap-anywhere">{value}</div>
      </TooltipContent>
    </Tooltip>
  )
}

type LogTitleButtonProps = {
  value: LogCellTextProps['value']
  fallbackId: string
  render: ReactElement
  className?: string
}

export function LogTitleButton({ value, fallbackId, render, className }: LogTitleButtonProps) {
  const missing = value == null || value === ''
  return (
    <Tooltip disabled={missing} onOpenChange={showOnlyWhenTruncated}>
      <TooltipTrigger
        {...logDetailTriggerProps}
        render={render}
        className={cn(
          'block w-full truncate rounded-sm text-start system-sm-medium text-text-secondary',
          !missing && className,
        )}
      >
        {missing ? (
          <>
            <LogCellPlaceholder />
            <span className="sr-only"> {fallbackId}</span>
          </>
        ) : (
          value
        )}
      </TooltipTrigger>
      <TooltipContent>
        <div className="max-h-[50dvh] overflow-y-auto wrap-anywhere">{value}</div>
      </TooltipContent>
    </Tooltip>
  )
}

type LogTableRowProps = {
  selected: boolean
  unreadLabel?: string
  children: ReactNode
}

export function LogTableRow({ selected, unreadLabel, children }: LogTableRowProps) {
  return (
    <tr
      className={cn(
        'h-10 cursor-pointer border-b border-divider-subtle hover:bg-background-default-hover [&>td:not(:first-child)]:px-3',
        selected && 'bg-background-default-hover',
      )}
      onClick={(event) => {
        const { target, currentTarget } = event
        if (
          !(target instanceof Element) ||
          !currentTarget.contains(target) ||
          target.closest('button, a')
        )
          return
        // Let the overlay trigger handle row clicks so it can restore focus on close.
        currentTarget.querySelector<HTMLButtonElement>(logDetailTriggerSelector)?.click()
      }}
    >
      <td className="p-0">
        {unreadLabel && (
          <>
            <span
              aria-hidden
              className="mx-auto block size-1.5 rounded-full bg-util-colors-blue-blue-500"
            />
            <span className="sr-only">{unreadLabel}</span>
          </>
        )}
      </td>
      {children}
    </tr>
  )
}
