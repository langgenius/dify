import { cn } from '@langgenius/dify-ui/cn'
import * as React from 'react'
import { focusRingClassName } from '../focus'

const stateMessageActionClassName = cn(
  'rounded-xs text-text-accent underline decoration-text-accent/70 decoration-1 underline-offset-[0.2em] hover:decoration-current hover:decoration-2 focus-visible:decoration-current active:opacity-80',
  focusRingClassName,
)

type StateMessageProps = {
  icon: string
  title: React.ReactNode
  compact?: boolean
  children?: React.ReactNode
}

function StateMessage({ icon, title, compact = false, children }: StateMessageProps) {
  return (
    <div
      className={cn(
        'flex flex-col items-center gap-1 px-6 text-center',
        compact ? 'pt-5 pb-3' : 'pt-8 pb-6',
      )}
    >
      <span
        aria-hidden="true"
        className={cn(
          'flex items-center justify-center rounded-[10px] border-[0.5px] border-divider-subtle bg-background-default-subtle text-text-quaternary',
          compact ? 'mb-1.5 size-9' : 'mb-2 size-10',
        )}
      >
        <span className={cn(icon, compact ? 'size-4.5' : 'size-5')} />
      </span>
      <p className="system-sm-medium wrap-anywhere text-text-secondary">{title}</p>
      {children}
    </div>
  )
}

export { StateMessage, stateMessageActionClassName }
