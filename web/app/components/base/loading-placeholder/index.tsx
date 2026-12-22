'use client'

import { cn } from '@langgenius/dify-ui/cn'
import { Spinner } from '@langgenius/dify-ui/spinner'
import { useTranslation } from 'react-i18next'

type LoadingPlaceholderProps = {
  label?: string
  className?: string
}

function LoadingPlaceholder({ label, className }: LoadingPlaceholderProps) {
  const { t } = useTranslation(['common'])

  return (
    <div className={cn('flex size-full items-center justify-center', className)}>
      <Spinner aria-label={label ?? t(($) => $.loading, { ns: 'common' })} />
    </div>
  )
}

/** Keeps the page background, for content that follows the startup screen and should not flash. */
function BlankLoadingPlaceholder({ className }: { className?: string }) {
  const { t } = useTranslation(['common'])

  return (
    <div
      role="status"
      aria-label={t(($) => $.loading, { ns: 'common' })}
      className={cn('size-full bg-background-body', className)}
    />
  )
}

/**
 * The only placeholder that covers the whole window: `index.html` shows its startup screen while this
 * is on screen. Anything inside a layout uses a placeholder for its own area.
 */
function StartupPlaceholder({ label }: { label?: string }) {
  return (
    <div
      data-app-loading
      role={label ? 'status' : undefined}
      aria-label={label}
      className="min-h-dvh flex-1 bg-background-body"
    />
  )
}

export { BlankLoadingPlaceholder, LoadingPlaceholder, StartupPlaceholder }
