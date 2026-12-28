'use client'

import type * as React from 'react'
import type { AccessibleName } from '../internal/accessible-name'
import { Progress as BaseProgress } from '@base-ui/react/progress'
import { cva } from 'class-variance-authority'
import { cn } from '../cn'

const spinnerVariants = cva('inline-flex shrink-0 text-text-accent', {
  variants: {
    size: {
      sm: 'size-3',
      md: 'size-4',
      lg: 'size-5',
    },
  },
  defaultVariants: { size: 'md' },
})

type SpinnerAppearanceProps = {
  /**
   * The size of the spinner.
   * @default 'md'
   */
  size?: 'sm' | 'md' | 'lg'
  /**
   * CSS class applied to the element.
   */
  className?: string
}

type SpinnerIconProps = SpinnerAppearanceProps

type SpinnerProps = SpinnerAppearanceProps &
  Pick<React.ComponentProps<'div'>, 'id' | 'aria-describedby'> &
  AccessibleName

/**
 * A decorative loading spinner graphic hidden from assistive technology.
 * Renders an `<svg>` element.
 */
function SpinnerIcon({ size = 'md', className }: SpinnerIconProps) {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      viewBox="0 0 16 16"
      fill="currentColor"
      className={cn(spinnerVariants({ size }), className)}
      data-dify-spinner=""
    >
      <rect x="9" width="7" height="7" rx="1" />
      <rect x="9" y="9" width="7" height="7" rx="1" opacity="0.5" />
      <rect y="9" width="7" height="7" rx="1" opacity="0.1" />
      <rect width="7" height="7" rx="1" opacity="0.2" />
    </svg>
  )
}

/**
 * An indeterminate loading indicator; requires `aria-label` or `aria-labelledby`.
 * Renders a `<div>` element.
 *
 * Upstream: [Base UI Progress](https://base-ui.com/react/components/progress)
 */
function Spinner({ size = 'md', className, ...props }: SpinnerProps) {
  return (
    <BaseProgress.Root
      {...props}
      value={null}
      aria-valuetext={undefined}
      className={cn(spinnerVariants({ size }), className)}
    >
      <SpinnerIcon className="size-full text-current" />
    </BaseProgress.Root>
  )
}

export { Spinner, SpinnerIcon }
export type { SpinnerIconProps, SpinnerProps }
