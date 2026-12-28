import { cn } from '@langgenius/dify-ui/cn'

/** Card shared by node traces and the tool calls nested in them; `data-open` marks it expanded. */
export const tracingItemClassName =
  'group rounded-[10px] border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg shadow-xs transition-[box-shadow,background-color] hover:shadow-sm not-data-open:hover:bg-components-panel-on-panel-item-bg-hover data-open:border-components-panel-border-subtle data-open:shadow-sm'

export const tracingItemHeaderClassName =
  'flex min-h-8 w-full items-center py-2 ps-1.5 pe-3 text-start'

export const tracingItemTitleClassName =
  'min-w-0 grow truncate system-sm-semibold-uppercase text-text-secondary'

const statusIconClassName: Record<string, string> = {
  succeeded: 'i-ri-checkbox-circle-fill text-text-success',
  failed: 'i-ri-error-warning-fill text-text-destructive',
  stop_unconfirmed: 'i-ri-alert-fill text-text-warning-secondary',
  stopped: 'i-ri-alert-fill text-text-warning-secondary',
  exception: 'i-ri-alert-fill text-text-warning-secondary',
  cancelled: 'i-ri-alert-fill text-text-warning-secondary',
  paused: 'i-ri-pause-circle-fill text-text-warning-secondary',
  queued: 'i-ri-time-line text-text-tertiary',
  running: 'i-ri-loader-2-line animate-spin text-text-accent motion-reduce:animate-none',
}

type TracingItemStatusProps = {
  status: string
  /** Localized status read in place of the icon. */
  label?: string
  className?: string
}

export function TracingItemStatus({ status, label, className }: TracingItemStatusProps) {
  const iconClassName = statusIconClassName[status]
  if (!iconClassName) return label ? <span className="sr-only">{label}</span> : null
  return (
    <span className={cn('flex size-4 shrink-0 items-center justify-center', className)}>
      {label && <span className="sr-only">{label}</span>}
      <span aria-hidden className={cn('size-4', iconClassName)} />
    </span>
  )
}
