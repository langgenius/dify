import type * as React from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { asMarkdown, md } from 'fumadocs-core/server'

type CalloutType = 'note' | 'tip' | 'warning' | 'danger'

const alertMarker: Record<CalloutType, string> = {
  note: 'NOTE',
  tip: 'TIP',
  warning: 'WARNING',
  danger: 'CAUTION',
}

const calloutPrefix: Record<CalloutType, string> = {
  note: 'Note:',
  tip: 'Tip:',
  warning: 'Warning:',
  danger: 'Danger:',
}

type CalloutProps = React.ComponentProps<'div'> & {
  type?: CalloutType
}

function Callout({ type = 'note', className, children, ...props }: CalloutProps) {
  const target = asMarkdown()
  if (target === 'search') return children
  if (target === 'markdown') return md.linePrefix('> ')`[!${alertMarker[type]}]\n${children}`
  return (
    <div
      role="note"
      data-type={type}
      data-measure=""
      className={cn(
        'group/callout docs-small relative flex gap-2 overflow-hidden rounded-xl border border-components-panel-border bg-components-panel-bg-blur p-4 text-text-secondary',
        className,
      )}
      {...props}
    >
      <div
        aria-hidden="true"
        className={cn(
          'absolute -inset-px bg-linear-108 to-background-gradient-mask-transparent opacity-40',
          'group-data-[type=note]/callout:from-components-badge-status-light-normal-halo',
          'group-data-[type=tip]/callout:from-components-badge-status-light-success-halo',
          'group-data-[type=warning]/callout:from-components-badge-status-light-warning-halo',
          'group-data-[type=danger]/callout:from-components-badge-status-light-error-halo',
        )}
      />
      <span
        aria-hidden="true"
        className={cn(
          'relative mt-0.75 size-4 shrink-0',
          'group-data-[type=note]/callout:i-ri-information-2-fill group-data-[type=note]/callout:text-text-accent',
          'group-data-[type=tip]/callout:i-ri-lightbulb-flash-fill group-data-[type=tip]/callout:text-text-success',
          'group-data-[type=warning]/callout:i-ri-alert-fill group-data-[type=warning]/callout:text-text-warning-secondary',
          'group-data-[type=danger]/callout:i-ri-error-warning-fill group-data-[type=danger]/callout:text-text-destructive',
        )}
      />
      <div className="relative min-w-0 flex-1 [&_:is(p,ul,ol)]:my-2 [&_ol]:list-decimal [&_ol]:ps-5 [&_ul]:list-disc [&_ul]:ps-5 [&>:last-child]:mb-0 [&>:nth-child(2)]:mt-0">
        <span className="sr-only">{calloutPrefix[type]} </span>
        {children}
      </div>
    </div>
  )
}

function CalloutTitle({ className, ...props }: React.ComponentProps<'p'>) {
  return <p className={cn('font-semibold text-text-primary', className)} {...props} />
}

function CalloutBody({ className, ...props }: React.ComponentProps<'div'>) {
  return <div className={cn('[&>:first-child]:mt-0 [&>:last-child]:mb-0', className)} {...props} />
}

export { Callout, CalloutBody, CalloutTitle }
export type { CalloutType }
