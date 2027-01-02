import type { ButtonProps } from '@langgenius/dify-ui/button'
import { Button } from '@langgenius/dify-ui/button'
import { useLayoutEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'

type RetryButtonProps = Pick<ButtonProps, 'size'> & {
  isRetrying?: boolean
  onRetry: () => void
}

/** Loads content again, and disappears once that content takes its place. */
export function RetryButton({ isRetrying = false, onRetry, size }: RetryButtonProps) {
  const { t } = useTranslation(['common'])
  const buttonRef = useRef<HTMLButtonElement>(null)

  // Removing the focused button would drop keyboard focus, so the dialog or region around it, which
  // opts in with `tabIndex={-1}`, takes it.
  useLayoutEffect(() => {
    const button = buttonRef.current
    if (!button) return
    return () => {
      if (button.ownerDocument.activeElement === button)
        button.closest<HTMLElement>('[tabindex="-1"]')?.focus()
    }
  }, [])

  return (
    <Button ref={buttonRef} size={size} loading={isRetrying} onClick={onRetry}>
      {t(($) => $['operation.retry'], { ns: 'common' })}
    </Button>
  )
}
