import type { TooltipChangeEventDetails } from '@langgenius/dify-ui/tooltip'
import type { AriaAttributes, ComponentProps, ReactElement, ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaCorner,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useLayoutEffect, useRef } from 'react'
import { logDetailTriggerProps, logDetailTriggerSelector } from './log-detail-trigger'

type LogTableProps = {
  label: string
  className?: string
  page: number | undefined
  limit: number | undefined
  children: ReactNode
}

export function LogTable({ label, className, page, limit, children }: LogTableProps) {
  const viewportRef = useRef<HTMLDivElement>(null)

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
      <tr className="h-7 *:bg-background-section-burn *:first:rounded-s-lg *:last:rounded-e-lg">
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
  indicator?: { label: string; icon: ReactNode }
  render: ReactElement
  className?: string
}

export function LogTitleButton({
  value,
  fallbackId,
  indicator,
  render,
  className,
}: LogTitleButtonProps) {
  const missing = value == null || value === ''
  return (
    <Tooltip
      disabled={missing && !indicator}
      onOpenChange={indicator ? undefined : showOnlyWhenTruncated}
    >
      <TooltipTrigger
        {...logDetailTriggerProps}
        render={render}
        className={cn(
          'block w-full truncate rounded-sm text-start system-sm-medium text-text-secondary',
          indicator && 'flex items-center gap-1.5',
          !missing && className,
        )}
      >
        {missing ? (
          <>
            <LogCellPlaceholder />
            <span className="sr-only"> {fallbackId}</span>
          </>
        ) : indicator ? (
          <span className="truncate">{value}</span>
        ) : (
          value
        )}
        {indicator?.icon}
      </TooltipTrigger>
      <TooltipContent>
        {indicator && indicator.label !== value && <div>{indicator.label}</div>}
        <div className="max-h-[50dvh] overflow-y-auto wrap-anywhere">{value}</div>
      </TooltipContent>
    </Tooltip>
  )
}

function LogTableRowShell({ className, ...props }: ComponentProps<'tr'>) {
  return (
    <tr
      className={cn(
        'h-10 border-b border-divider-subtle [&>td:not([data-unread-cell])]:px-3',
        className,
      )}
      {...props}
    />
  )
}

type LogTableRowProps = {
  selected?: boolean
  children: ReactNode
}

export function LogTableRow({ selected, children }: LogTableRowProps) {
  return (
    <LogTableRowShell
      className={cn(
        'cursor-pointer -outline-offset-2 outline-state-accent-solid hover:bg-background-default-hover has-[[data-log-detail-trigger]:focus-visible]:outline-2 has-[[data-log-detail-trigger]:focus-visible]:outline-solid [&_[data-log-detail-trigger]:focus-visible]:outline-none',
        selected === undefined
          ? 'has-[[data-log-detail-trigger][aria-expanded=true]]:bg-background-default-hover'
          : selected && 'bg-background-default-hover',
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
      {children}
    </LogTableRowShell>
  )
}

export function LogTableSkeletonRow({ columns }: { columns: number }) {
  return (
    <LogTableRowShell aria-hidden="true">
      {Array.from({ length: columns }, (_, index) => (
        <td key={index}>
          <SkeletonText className="w-3/4 system-sm-regular" />
        </td>
      ))}
    </LogTableRowShell>
  )
}

export function LogUnreadCell({ label }: { label?: string }) {
  return (
    <td data-unread-cell className="p-0">
      {label && (
        <>
          <span
            aria-hidden
            className="mx-auto block size-1.5 rounded-full bg-util-colors-blue-blue-500"
          />
          <span className="sr-only">{label}</span>
        </>
      )}
    </td>
  )
}
