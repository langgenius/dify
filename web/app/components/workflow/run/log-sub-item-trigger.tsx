import type { ComponentProps, ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'

type LogSubItemTriggerProps = Omit<ComponentProps<'button'>, 'type'> & {
  /** Icon class of the leading 16px glyph. */
  icon: string
  /** Supplementary text before the arrow, such as a not-executed count. */
  meta?: ReactNode
}

/** Full-width row that opens a node's nested logs: retries, iterations, loops or tool calls. */
export function LogSubItemTrigger({
  icon,
  meta,
  className,
  children,
  ...props
}: LogSubItemTriggerProps) {
  return (
    <button
      type="button"
      className={cn(
        'flex min-h-8 w-full items-center gap-1 rounded-lg bg-components-button-tertiary-bg py-1.5 ps-3 pe-2 text-start system-sm-medium text-text-secondary hover:bg-components-button-tertiary-bg-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
        className,
      )}
      {...props}
    >
      <span className="flex min-w-0 grow items-center gap-1.5">
        <span aria-hidden className={cn('size-4 shrink-0', icon)} />
        <span className="flex min-w-0 items-center gap-1">{children}</span>
      </span>
      {meta && <span className="shrink-0 system-sm-regular text-text-tertiary">{meta}</span>}
      <span aria-hidden className="i-ri-arrow-right-line size-4 shrink-0 text-text-tertiary" />
    </button>
  )
}
