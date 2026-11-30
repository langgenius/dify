import type { ComponentProps } from 'react'
import { Avatar, AvatarFallback } from '@langgenius/dify-ui/avatar'
import { cn } from '@langgenius/dify-ui/cn'
import { RiCheckLine, RiCloseLine } from '@remixicon/react'
import AppIcon from '@/app/components/base/app-icon'
import { shouldUseMcpIcon } from '@/utils/mcp'
import PluginIdentityIcon from '../../marketplace/plugin-identity-icon'

const iconSizeMap = {
  xs: 'w-4 h-4 text-base',
  tiny: 'w-6 h-6 text-base',
  small: 'w-8 h-8',
  medium: 'w-9 h-9',
  large: 'w-10 h-10',
}

const iconPixelSizeMap = {
  xs: 16,
  tiny: 24,
  small: 32,
  medium: 36,
  large: 40,
} as const

type IconSize = keyof typeof iconSizeMap

const Icon = ({
  className,
  src,
  marketplaceIdentity,
  installed = false,
  installFailed = false,
  size = 'large',
}: {
  className?: string
  src:
    | string
    | {
        content: string
        background: string
      }
  marketplaceIdentity?: Pick<ComponentProps<typeof PluginIdentityIcon>, 'category' | 'darkSrc'>
  installed?: boolean
  installFailed?: boolean
  size?: IconSize
}) => {
  const iconClassName =
    'flex justify-center items-center gap-2 absolute bottom-[-4px] right-[-4px] w-[18px] h-[18px] rounded-full border-2 border-components-panel-bg'
  let artwork
  if (marketplaceIdentity) {
    artwork = (
      <PluginIdentityIcon size={iconPixelSizeMap[size]} src={src} {...marketplaceIdentity} />
    )
  } else if (typeof src === 'object') {
    return (
      <div className={cn('relative', className)}>
        {shouldUseMcpIcon(src) ? (
          <Avatar
            aria-hidden="true"
            className={cn('rounded-md border-[0.5px] border-divider-regular', iconSizeMap[size])}
          >
            <AvatarFallback
              className="text-text-primary-on-surface"
              style={{ background: src.background || '#FFEAD5' }}
            >
              <span className="i-custom-vender-other-mcp size-8" />
            </AvatarFallback>
          </Avatar>
        ) : (
          <AppIcon
            size={size}
            icon={{ icon_type: 'emoji', icon: src.content, icon_background: src.background }}
            className="rounded-md"
          />
        )}
      </div>
    )
  } else {
    artwork = (
      <img
        alt=""
        className="size-full rounded-md object-contain object-center"
        decoding="async"
        height={iconPixelSizeMap[size]}
        loading="lazy"
        src={src}
        width={iconPixelSizeMap[size]}
        onError={({ currentTarget }) => {
          currentTarget.style.display = 'none'
        }}
      />
    )
  }

  return (
    <div
      className={cn(
        'relative shrink-0',
        !marketplaceIdentity && 'rounded-md',
        iconSizeMap[size],
        className,
      )}
    >
      {artwork}
      {installed && (
        <div className={cn(iconClassName, 'bg-state-success-solid')}>
          <RiCheckLine className="size-3 text-text-primary-on-surface" />
        </div>
      )}
      {installFailed && (
        <div className={cn(iconClassName, 'bg-state-destructive-solid')}>
          <RiCloseLine className="size-3 text-text-primary-on-surface" />
        </div>
      )}
    </div>
  )
}

export default Icon
