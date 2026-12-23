import type { ComponentProps, ReactElement } from 'react'
import { cn } from '@langgenius/dify-ui/cn'

const toneClassNames = {
  neutral: 'bg-background-section-burn text-text-tertiary',
  accent: 'bg-util-colors-indigo-indigo-200 text-util-colors-indigo-indigo-700',
  destructive: 'bg-util-colors-red-red-100 text-util-colors-red-red-600',
} as const

type CardStatusProps = ComponentProps<'div'> & {
  tone?: keyof typeof toneClassNames
  icon?: ReactElement
}

/** Corner badge for a list card's status. Give it an id and point the card entry's description at it. */
export function CardStatus({
  tone = 'neutral',
  icon,
  children,
  className,
  ...props
}: CardStatusProps) {
  const toneClassName = toneClassNames[tone]
  return (
    <div
      data-card-status=""
      className="pointer-events-none absolute inset-e-0 top-[-0.5px] flex h-5 items-start overflow-hidden"
    >
      <div
        className={cn(
          'h-5 w-3 [clip-path:polygon(0_0,100%_0,100%_100%)] rtl:-scale-x-100',
          toneClassName,
        )}
      />
      <div
        className={cn(
          'flex h-5 items-center gap-0.5 ps-0.5 pe-2 system-2xs-medium-uppercase',
          toneClassName,
          className,
        )}
        {...props}
      >
        {icon}
        {children}
      </div>
    </div>
  )
}
