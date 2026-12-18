'use client'

import type { ComponentProps } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useTranslation } from 'react-i18next'

export type AutoAvatarButtonProps = {
  /** Whether an auto-generated avatar is active (shows shuffle affordance) vs switching from a manual icon. */
  isAutoActive: boolean
  isGenerating: boolean
  disabled?: boolean
  size?: ComponentProps<typeof IconButton>['size']
  className?: string
  onClick: () => void
}

/**
 * Companion action next to an IconPicker trigger to generate or shuffle an Agent Face avatar.
 */
export function AutoAvatarButton({
  isAutoActive,
  isGenerating,
  disabled = false,
  size = 'xs',
  className,
  onClick,
}: AutoAvatarButtonProps) {
  const { t } = useTranslation(['app'])
  const label = isAutoActive
    ? t(($) => $['iconPicker.shuffleAvatar'], { ns: 'app' })
    : t(($) => $['iconPicker.generateAvatar'], { ns: 'app' })

  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <IconButton
            type="button"
            variant="secondary"
            size={size}
            disabled={disabled}
            aria-label={label}
            className={className}
            onClick={onClick}
          >
            <span
              aria-hidden="true"
              className={cn(
                isAutoActive || isGenerating ? 'i-ri-refresh-line' : 'i-ri-sparkling-line',
                size === 'xs' ? 'size-3.5' : 'size-4',
                isGenerating && 'motion-safe:animate-spin',
              )}
            />
          </IconButton>
        }
      />
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  )
}
