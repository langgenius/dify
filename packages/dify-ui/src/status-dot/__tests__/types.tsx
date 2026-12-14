import type {
  StatusDotProps,
  StatusDotSkeletonProps,
  StatusDotStatus,
} from '@langgenius/dify-ui/status-dot'
import type * as React from 'react'
import { StatusDot, StatusDotSkeleton } from '@langgenius/dify-ui/status-dot'
import { expectTypeOf } from 'vite-plus/test'

export function statusDotTypeContracts(spanRef: React.Ref<HTMLSpanElement>) {
  expectTypeOf<StatusDotStatus>().toEqualTypeOf<
    'success' | 'warning' | 'error' | 'normal' | 'disabled'
  >()
  expectTypeOf<NonNullable<StatusDotProps['status']>>().toEqualTypeOf<StatusDotStatus>()
  expectTypeOf<NonNullable<StatusDotProps['size']>>().toEqualTypeOf<'small' | 'medium'>()
  expectTypeOf<NonNullable<StatusDotSkeletonProps['size']>>().toEqualTypeOf<'small' | 'medium'>()

  const validDots = [
    <StatusDot key="default" ref={spanRef} className="shrink-0" data-testid="dot" />,
    <StatusDot key="success" status="success" size="small" />,
    <StatusDot key="warning" status="warning" size="medium" />,
    <StatusDot key="error" status="error" size="small" />,
    <StatusDot key="normal" status="normal" size="medium" />,
    <StatusDot key="disabled" status="disabled" />,
    <StatusDotSkeleton
      key="skeleton-small"
      ref={spanRef}
      size="small"
      className="shrink-0"
      data-testid="skeleton"
    />,
    <StatusDotSkeleton key="skeleton-medium" size="medium" />,
  ]

  // @ts-expect-error StatusDot is decorative and does not accept children.
  const dotChildren = <StatusDot>Online</StatusDot>
  // @ts-expect-error StatusDotSkeleton is decorative and does not accept children.
  const skeletonChildren = <StatusDotSkeleton>Loading</StatusDotSkeleton>

  // @ts-expect-error StatusDot is decorative and forbids ARIA roles.
  const dotRole = <StatusDot role="status" />
  // @ts-expect-error StatusDotSkeleton is decorative and forbids ARIA roles.
  const skeletonRole = <StatusDotSkeleton role="presentation" />

  // @ts-expect-error StatusDot is decorative and must not enter tab order.
  const dotTabIndex = <StatusDot tabIndex={0} />
  // @ts-expect-error StatusDotSkeleton is decorative and must not enter tab order.
  const skeletonTabIndex = <StatusDotSkeleton tabIndex={0} />

  // @ts-expect-error Status semantics belong to the surrounding text, not StatusDot.
  const dotAriaLabel = <StatusDot aria-label="Online" />
  // @ts-expect-error Status semantics belong to the surrounding text, not StatusDotSkeleton.
  const skeletonAriaLabel = <StatusDotSkeleton aria-label="Loading" />

  // @ts-expect-error Decorative span forbids aria-labelledby.
  const dotAriaLabelledBy = <StatusDot aria-labelledby="status-label" />
  // @ts-expect-error Decorative span forbids aria-describedby.
  const dotAriaDescribedBy = <StatusDot aria-describedby="status-help" />
  // @ts-expect-error Decorative span forbids aria-labelledby.
  const skeletonAriaLabelledBy = <StatusDotSkeleton aria-labelledby="status-label" />
  // @ts-expect-error Decorative span forbids aria-describedby.
  const skeletonAriaDescribedBy = <StatusDotSkeleton aria-describedby="status-help" />

  // @ts-expect-error StatusDot owns aria-hidden="true" and forbids overriding it.
  const dotAriaHiddenFalse = <StatusDot aria-hidden={false} />
  // @ts-expect-error StatusDot owns aria-hidden="true" and forbids passing aria-* attributes.
  const dotAriaHiddenTrue = <StatusDot aria-hidden="true" />
  // @ts-expect-error StatusDotSkeleton owns aria-hidden="true" and forbids overriding it.
  const skeletonAriaHiddenFalse = <StatusDotSkeleton aria-hidden={false} />
  // @ts-expect-error StatusDotSkeleton owns aria-hidden="true" and forbids passing aria-* attributes.
  const skeletonAriaHiddenTrue = <StatusDotSkeleton aria-hidden="true" />

  // @ts-expect-error status does not accept null.
  const nullStatus = <StatusDot status={null} />
  // @ts-expect-error Only defined status tokens are allowed.
  const invalidStatus = <StatusDot status="info" />
  // @ts-expect-error size does not accept null.
  const nullDotSize = <StatusDot size={null} />
  // @ts-expect-error Only defined size tokens are allowed.
  const invalidDotSize = <StatusDot size="large" />

  // @ts-expect-error size does not accept null.
  const nullSkeletonSize = <StatusDotSkeleton size={null} />
  // @ts-expect-error Only defined size tokens are allowed.
  const invalidSkeletonSize = <StatusDotSkeleton size="large" />
  // @ts-expect-error StatusDotSkeleton does not accept a status variant.
  const skeletonStatus = <StatusDotSkeleton status="success" />

  return {
    dotAriaDescribedBy,
    dotAriaHiddenFalse,
    dotAriaHiddenTrue,
    dotAriaLabel,
    dotAriaLabelledBy,
    dotChildren,
    dotRole,
    dotTabIndex,
    invalidDotSize,
    invalidSkeletonSize,
    invalidStatus,
    nullDotSize,
    nullSkeletonSize,
    nullStatus,
    skeletonAriaDescribedBy,
    skeletonAriaHiddenFalse,
    skeletonAriaHiddenTrue,
    skeletonAriaLabel,
    skeletonAriaLabelledBy,
    skeletonChildren,
    skeletonRole,
    skeletonStatus,
    skeletonTabIndex,
    validDots,
  }
}
