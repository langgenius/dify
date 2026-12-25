import type { ComponentProps } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import PluginIdentityIcon from '../../marketplace/plugin-identity-icon'

const iconSizes = {
  xs: 16,
  tiny: 24,
  small: 32,
  medium: 36,
  large: 40,
} as const

type Props = Omit<ComponentProps<typeof PluginIdentityIcon>, 'size'> & {
  installed?: boolean
  installFailed?: boolean
  size?: keyof typeof iconSizes
}

export default function Icon({
  className,
  installed,
  installFailed,
  size = 'large',
  ...artwork
}: Props) {
  const tile = <PluginIdentityIcon size={iconSizes[size]} className={className} {...artwork} />
  if (!installed && !installFailed) return tile
  const badge =
    'absolute -bottom-1 -inset-e-1 flex size-4.5 items-center justify-center rounded-full border-2 border-components-panel-bg'
  return (
    <span className="relative inline-flex shrink-0 self-start">
      {tile}
      {installed && (
        <span className={cn(badge, 'bg-state-success-solid')}>
          <span className="i-ri-check-line size-3 text-text-primary-on-surface forced-colors:bg-[CanvasText] forced-colors:forced-color-adjust-none" />
        </span>
      )}
      {installFailed && (
        <span className={cn(badge, 'bg-state-destructive-solid')}>
          <span className="i-ri-close-line size-3 text-text-primary-on-surface forced-colors:bg-[CanvasText] forced-colors:forced-color-adjust-none" />
        </span>
      )}
    </span>
  )
}
