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

  // Removing the focused button would drop keyboard focus out of the dialog around it.
  useLayoutEffect(() => {
    const button = buttonRef.current
    if (!button) return
    return () => {
      if (button.ownerDocument.activeElement === button)
        button.closest<HTMLElement>('[role="dialog"], [role="alertdialog"]')?.focus()
    }
  }, [])

  return (
    <Button ref={buttonRef} size={size} loading={isRetrying} onClick={onRetry}>
      {t(($) => $['operation.retry'], { ns: 'common' })}
    </Button>
  )
}
