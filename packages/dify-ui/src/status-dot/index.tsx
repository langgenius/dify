'use client'

import type * as React from 'react'
import type { NonNullableVariantProps } from '../internal/variant-props'
import { cva } from 'class-variance-authority'
import { cn } from '../cn'

const statusDotVariants = cva('block shrink-0 border border-solid', {
  variants: {
    status: {
      success:
        'border-components-badge-status-light-success-border-inner bg-components-badge-status-light-success-bg shadow-status-indicator-green-shadow',
      warning:
        'border-components-badge-status-light-warning-border-inner bg-components-badge-status-light-warning-bg shadow-status-indicator-warning-shadow',
      error:
        'border-components-badge-status-light-error-border-inner bg-components-badge-status-light-error-bg shadow-status-indicator-red-shadow',
      normal:
        'border-components-badge-status-light-normal-border-inner bg-components-badge-status-light-normal-bg shadow-status-indicator-blue-shadow',
      disabled:
        'border-components-badge-status-light-disabled-border-inner bg-components-badge-status-light-disabled-bg shadow-status-indicator-gray-shadow',
    },
    size: {
      sm: 'size-1.5 rounded-xs',
      md: 'size-2 rounded-[3px]',
    },
  },
  defaultVariants: {
    status: 'success',
    size: 'md',
  },
})

const statusDotSkeletonVariants = cva(
  'block shrink-0 border border-transparent bg-text-primary opacity-30',
  {
    variants: {
      size: {
        sm: 'size-1.5 rounded-xs',
        md: 'size-2 rounded-[3px]',
      },
    },
    defaultVariants: {
      size: 'md',
    },
  },
)

type StatusDotVariantProps = NonNullableVariantProps<typeof statusDotVariants>

type StatusDotStatus = NonNullable<StatusDotVariantProps['status']>
type StatusDotSize = NonNullable<StatusDotVariantProps['size']>

type DecorativeSpanProps = Omit<
  React.ComponentProps<'span'>,
  'children' | 'role' | 'tabIndex' | keyof React.AriaAttributes
> & {
  [Key in keyof React.AriaAttributes]?: never
} & {
  role?: never
  tabIndex?: never
}

type StatusDotProps = DecorativeSpanProps & {
  /**
   * The status the dot's color represents.
   * @default 'success'
   */
  status?: StatusDotStatus
  /**
   * The size of the dot.
   * @default 'md'
   */
  size?: StatusDotSize
}

type StatusDotSkeletonProps = DecorativeSpanProps & {
  /**
   * The size of the dot.
   * @default 'md'
   */
  size?: StatusDotSize
}

/**
 * A decorative status dot hidden from assistive technology.
 * Renders a `<span>` element.
 *
 * Always pair with visible status text owned by the surrounding component.
 */
function StatusDot({ className, status = 'success', size = 'md', ...props }: StatusDotProps) {
  return (
    <span
      {...props}
      className={cn(statusDotVariants({ status, size }), className)}
      aria-hidden="true"
    />
  )
}

/**
 * A loading placeholder in the shape of a status dot, hidden from assistive technology.
 * Renders a `<span>` element.
 */
function StatusDotSkeleton({ className, size = 'md', ...props }: StatusDotSkeletonProps) {
  return (
    <span
      {...props}
      className={cn(statusDotSkeletonVariants({ size }), className)}
      aria-hidden="true"
    />
  )
}

export { StatusDot, StatusDotSkeleton }

export type { StatusDotProps, StatusDotSkeletonProps, StatusDotStatus }
