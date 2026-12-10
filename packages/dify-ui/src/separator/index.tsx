'use client'

import { Separator as BaseSeparator } from '@base-ui/react/separator'
import { cva } from 'class-variance-authority'
import { cn } from '../cn'
import { resolveClassName } from '../internal/resolve-class-name'

const separatorVariants = cva('shrink-0', {
  variants: {
    orientation: {
      horizontal: 'h-px w-full',
      vertical: 'h-full w-px',
    },
    variant: {
      solid: 'bg-divider-regular',
      gradient: 'bg-linear-to-r from-divider-regular to-background-gradient-mask-transparent',
    },
  },
})

type SeparatorProps = BaseSeparator.Props & {
  /**
   * Whether the line is purely visual and hidden from assistive technology.
   * Set it for lines that do not separate content groups.
   * @default false
   */
  decorative?: boolean
  /**
   * The line style; `'gradient'` fades out toward the right.
   * @default 'solid'
   */
  variant?: 'solid' | 'gradient'
}

/**
 * A horizontal or vertical divider between content groups.
 * Renders a `<div>` element.
 *
 * Upstream: [Base UI Separator](https://base-ui.com/react/components/separator)
 */
function Separator({
  decorative = false,
  orientation = 'horizontal',
  variant = 'solid',
  className,
  ...props
}: SeparatorProps) {
  return (
    <BaseSeparator
      orientation={orientation}
      role={decorative ? 'none' : 'separator'}
      aria-orientation={decorative ? undefined : orientation}
      className={(state) =>
        cn(separatorVariants({ orientation, variant }), resolveClassName(className, state))
      }
      {...props}
    />
  )
}

export { Separator }
export type { SeparatorProps }
