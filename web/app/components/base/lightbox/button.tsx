import type { IconButtonProps } from '@langgenius/dify-ui/icon-button'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'

type LightboxButtonProps = Omit<
  IconButtonProps,
  'aria-label' | 'aria-labelledby' | 'children' | 'className' | 'size' | 'variant' | 'tone'
> & {
  label: string
  iconClassName: string
  className?: string
}

/** An icon button that stays readable over any image. */
function LightboxButton({ label, iconClassName, className, ...props }: LightboxButtonProps) {
  return (
    <IconButton
      size="lg"
      aria-label={label}
      className={cn(
        'border border-white/15 bg-black/75 text-text-primary-on-surface backdrop-blur-sm hover:border-white/30 hover:bg-black/90 hover:text-text-primary-on-surface data-disabled:text-white/30 data-disabled:hover:border-white/15 data-disabled:hover:bg-black/75 data-disabled:hover:text-white/30',
        className,
      )}
      {...props}
    >
      <span aria-hidden className={cn('size-4', iconClassName)} />
    </IconButton>
  )
}

function LightboxAction({ label, ...props }: Omit<LightboxButtonProps, 'className'>) {
  return (
    <Tooltip>
      <TooltipTrigger render={<LightboxButton label={label} focusableWhenDisabled {...props} />} />
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  )
}

export { LightboxAction, LightboxButton }
