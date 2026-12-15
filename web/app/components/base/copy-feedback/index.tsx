'use client'
import type { IconButtonProps } from '@langgenius/dify-ui/icon-button'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useClipboard } from 'foxact/use-clipboard'
import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'

type CopyFeedbackProps = Pick<IconButtonProps, 'ref' | 'size' | 'onClick'> & {
  content: string
  className?: string
  copiedLabel?: string
  copyLabel?: string
  onCopyError?: () => void
}

export function CopyFeedback({
  ref,
  size,
  content,
  className,
  copiedLabel,
  copyLabel,
  onClick,
  onCopyError,
}: CopyFeedbackProps) {
  const { t } = useTranslation(['common'])
  // Rely on useClipboard's own timer to flip `copied` back to false so the
  // "Copied" tooltip stays visible long enough to be read, matching the
  // KeyValueItem pattern. Do NOT reset on mouse leave.
  const { copied, copy } = useClipboard({ timeout: 2000, onCopyError })

  const tooltipText = copied
    ? (copiedLabel ?? t(($) => $['operation.copied'], { ns: 'common' }))
    : (copyLabel ?? t(($) => $['operation.copy'], { ns: 'common' }))
  /* v8 ignore next -- i18n test mock always returns a non-empty string; runtime fallback is defensive. -- @preserve */
  const safeText = tooltipText || ''
  const iconSizeClass = size === 'xs' || size === 'sm' ? 'size-3.5' : 'size-4'

  const handleCopy = useCallback<NonNullable<IconButtonProps['onClick']>>(
    (event) => {
      copy(content)
      onClick?.(event)
    },
    [copy, content, onClick],
  )

  return (
    <Tooltip>
      <TooltipTrigger
        closeOnClick={false}
        render={
          <IconButton
            ref={ref}
            size={size}
            aria-label={safeText}
            className={className}
            onClick={handleCopy}
          >
            <span
              aria-hidden="true"
              className={cn(iconSizeClass, copied ? 'i-ri-clipboard-fill' : 'i-ri-clipboard-line')}
            />
          </IconButton>
        }
      />
      <TooltipContent>{safeText}</TooltipContent>
    </Tooltip>
  )
}
