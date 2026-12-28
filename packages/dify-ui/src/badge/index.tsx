'use client'

import type { NonNullableVariantProps } from '../internal/variant-props'
import { cva } from 'class-variance-authority'
import { cn } from '../cn'
import { mergeProps } from '../merge-props'
import { useRender } from '../use-render'

const badgeVariants = cva(
  'inline-flex shrink-0 items-center justify-center bg-components-badge-bg-dimm whitespace-nowrap tabular-nums inset-ring-1 forced-colors:outline-1 forced-colors:-outline-offset-1',
  {
    variants: {
      /**
       * The semantic color of the badge's text and inset ring.
       * Use `'on-surface'` on a primary button or other dark, saturated surface.
       * @default 'neutral'
       */
      tone: {
        neutral: 'text-text-tertiary inset-ring-divider-deep',
        accent: 'text-text-accent inset-ring-text-accent',
        success: 'text-text-success inset-ring-text-success',
        warning: 'text-text-warning inset-ring-text-warning',
        destructive: 'text-text-destructive inset-ring-text-destructive',
        'on-surface': 'text-text-primary-on-surface inset-ring-text-primary-on-surface',
      },
      /**
       * The height, padding, corner radius, and type scale of the badge.
       * @default 'sm'
       */
      size: {
        xs: 'min-w-4 gap-0.5 rounded-[5px] px-1 py-0.5 system-2xs-medium',
        sm: 'min-w-4.5 gap-0.5 rounded-[5px] px-1.25 py-0.75 system-2xs-medium',
        md: 'min-w-5 gap-0.75 rounded-md px-1.25 py-0.5 system-xs-medium',
      },
    },
    defaultVariants: {
      tone: 'neutral',
      size: 'sm',
    },
  },
)

type BadgeVariantProps = NonNullableVariantProps<typeof badgeVariants>
type BadgeTone = NonNullable<BadgeVariantProps['tone']>

type BadgeProps = useRender.ComponentProps<'span'> & BadgeVariantProps

/**
 * A compact inline label that marks an item's status, category, or count.
 * Renders a `<span>` element.
 */
function Badge({ className, tone, size, render, ...props }: BadgeProps) {
  return useRender({
    defaultTagName: 'span',
    render,
    props: mergeProps<'span'>(
      {
        className: cn(badgeVariants({ tone, size }), className),
      },
      props,
    ),
  })
}

export { Badge }
export type { BadgeProps, BadgeTone }
