import type { AriaAttributes, MouseEventHandler, ReactNode } from 'react'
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
import { showOnlyWhenTruncated } from './log-cell-tooltip'

type LogTableProps = {
  label: string
  className: string
  children: ReactNode
}

export function LogTable({ label, className, children }: LogTableProps) {
  return (
    <ScrollArea className="h-full min-w-0 overflow-hidden">
      <ScrollAreaViewport
        role="region"
        aria-label={label}
        className="@container scroll-pt-7 overscroll-contain"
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

type LogCellTextProps = {
  value?: string | number | null
  className?: string
  note?: ReactNode
}

export function LogCellText({ value, className, note }: LogCellTextProps) {
  if (value == null || value === '') return <LogCellPlaceholder />
  if (typeof value === 'number') return value

  return (
    <Tooltip onOpenChange={note ? undefined : showOnlyWhenTruncated}>
      <TooltipTrigger
        render={<span className={cn('block min-w-0 truncate', className)}>{value}</span>}
      />
      <TooltipContent>
        <div className="max-h-[50dvh] overflow-y-auto wrap-anywhere">{value}</div>
        {note}
      </TooltipContent>
    </Tooltip>
  )
}

type LogTableRowProps = {
  selected: boolean
  unreadLabel?: string
  onClick: MouseEventHandler<HTMLTableRowElement>
  children: ReactNode
}

export function LogTableRow({ selected, unreadLabel, onClick, children }: LogTableRowProps) {
  return (
    <tr
      className={cn(
        'h-10 cursor-pointer border-b border-divider-subtle hover:bg-background-default-hover [&>td:not(:first-child)]:px-3',
        selected && 'bg-background-default-hover',
      )}
      onClick={onClick}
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
