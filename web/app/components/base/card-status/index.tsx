import type { ComponentProps, ReactElement } from 'react'
import { cn } from '@langgenius/dify-ui/cn'

const toneClassNames = {
  neutral: 'text-text-tertiary before:bg-background-section-burn',
  accent: 'text-util-colors-indigo-indigo-700 before:bg-util-colors-indigo-indigo-200',
  destructive: 'text-util-colors-red-red-600 before:bg-util-colors-red-red-100',
} as const

type CardStatusProps = ComponentProps<'div'> & {
  /** @default 'neutral' */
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
  return (
    <div
      data-card-status=""
      className={cn(
        "pointer-events-none absolute inset-e-0 top-[-0.5px] isolate flex h-5 items-center gap-0.5 ps-3.25 pe-2 system-2xs-medium-uppercase before:absolute before:inset-0 before:-z-1 before:content-[''] before:[clip-path:polygon(0_0,100%_0,100%_100%,13px_100%,11.25px_19.8px,9.6px_19.2px,8.15px_18.2px,7px_16.9px,6.15px_15.35px)] rtl:before:-scale-x-100",
        toneClassNames[tone],
        className,
      )}
      {...props}
    >
      {icon}
      {children}
    </div>
  )
}
