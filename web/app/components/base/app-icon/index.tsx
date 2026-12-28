import type { ReactNode } from 'react'
import type { StoredAppIcon } from './resolve'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { cn } from '@langgenius/dify-ui/cn'
import { cva } from 'class-variance-authority'
import { AgentFaceArt } from '@/app/components/base/agent-faces/art'
import { resolveAppIcon } from './resolve'

export type AppIconProps = {
  icon?: StoredAppIcon | null
  fallback?: { content: ReactNode; background?: string | null }
  size?: 'xs' | 'tiny' | 'small' | 'medium' | 'large' | 'xl' | 'xxl'
  shape?: 'square' | 'circle'
  className?: string
} & ({ decorative?: true; label?: never } | { decorative: false; label: string })

const appIconVariants = cva('border-[0.5px] border-divider-regular leading-none', {
  variants: {
    size: {
      xs: 'size-4 rounded-sm text-xs',
      tiny: 'size-6 rounded-md text-base',
      small: 'size-8 rounded-lg text-xl',
      medium: 'size-9 rounded-[10px] text-[22px]',
      large: 'size-10 rounded-[10px] text-2xl',
      xl: 'size-12 rounded-xl text-[28px]',
      xxl: 'size-14 rounded-2xl text-[32px]',
    },
    shape: {
      square: '',
      circle: 'rounded-full',
    },
  },
})

export default function AppIcon({
  icon,
  fallback,
  size = 'medium',
  shape = 'square',
  decorative = true,
  label,
  className,
}: AppIconProps) {
  const resolved = resolveAppIcon(icon)
  const cssBackground = (value?: string | null) =>
    value && !value.includes('/') ? value : undefined
  const background =
    (resolved?.type === 'emoji' ? cssBackground(icon?.icon_background) : undefined) ||
    cssBackground(fallback?.background) ||
    '#FFEAD5'

  return (
    <Avatar
      className={cn(appIconVariants({ size, shape }), className)}
      aria-hidden={decorative || undefined}
      role={decorative ? undefined : 'img'}
      aria-label={decorative ? undefined : label}
    >
      {resolved?.type === 'face' ? (
        <AgentFaceArt
          face={resolved.face}
          background={icon?.icon_background}
          shape={shape}
          detail={size === 'xs' ? 'tiny' : size === 'tiny' || size === 'small' ? 'compact' : 'full'}
        />
      ) : (
        <AvatarFallback className="bg-transparent font-normal text-inherit" style={{ background }}>
          {resolved?.type === 'emoji' ? resolved.emoji : (fallback?.content ?? '🤖')}
        </AvatarFallback>
      )}
      {resolved?.type === 'image' && (
        <AvatarImage src={resolved.src} alt="" className="object-fill" />
      )}
    </Avatar>
  )
}
