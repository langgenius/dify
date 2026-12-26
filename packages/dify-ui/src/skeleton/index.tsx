'use client'

import type { DecorativeSpanProps } from '../internal/decorative'
import { cn } from '../cn'

type SkeletonProps = Omit<DecorativeSpanProps, 'style' | 'dangerouslySetInnerHTML'>

/**
 * A loading placeholder that takes the size and radius of the shape it stands in for, hidden from
 * assistive technology.
 * Renders a `<span>` element.
 */
function Skeleton({ className, ...props }: SkeletonProps) {
  return (
    <span
      {...props}
      className={cn('block shrink-0 rounded-xs', className)}
      aria-hidden="true"
      data-dify-skeleton=""
    />
  )
}

type SkeletonTextProps = SkeletonProps

/**
 * A loading placeholder for one line of text, as tall as a line of the surrounding typography and
 * hidden from assistive technology.
 * Renders a `<span>` element.
 */
function SkeletonText({ className, ...props }: SkeletonTextProps) {
  return (
    <span
      {...props}
      className={cn('flex h-lh min-h-lh max-w-full items-center', className)}
      aria-hidden="true"
    >
      <Skeleton className="h-[max(0.5rem,0.5em)] w-full" />
    </span>
  )
}

export { Skeleton, SkeletonText }

export type { SkeletonProps, SkeletonTextProps }
