import type { MouseEventHandler, ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaCorner,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'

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

type LogTableRowProps = {
  selected: boolean
  unread: boolean
  unreadLabel: string
  onClick: MouseEventHandler<HTMLTableRowElement>
  children: ReactNode
}

export function LogTableRow({
  selected,
  unread,
  unreadLabel,
  onClick,
  children,
}: LogTableRowProps) {
  return (
    <tr
      className={cn(
        'h-10 cursor-pointer border-b border-divider-subtle hover:bg-background-default-hover [&>td:not(:first-child)]:px-3',
        selected && 'bg-background-default-hover',
      )}
      onClick={onClick}
    >
      <td className="p-0">
        {unread && (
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
