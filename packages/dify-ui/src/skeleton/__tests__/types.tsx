import type { SkeletonProps, SkeletonTextProps } from '@langgenius/dify-ui/skeleton'
import type * as React from 'react'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { expectTypeOf } from 'vite-plus/test'

export function skeletonTypeContracts(ref: React.Ref<HTMLSpanElement>) {
  expectTypeOf<SkeletonTextProps>().toEqualTypeOf<SkeletonProps>()

  const valid = [
    <Skeleton key="shape" ref={ref} className="size-10" data-testid="shape" />,
    <SkeletonText key="text" ref={ref} className="w-36 system-sm-medium" />,
  ]

  // @ts-expect-error Skeleton is a placeholder and does not hold content.
  const withChildren = <Skeleton>Loading</Skeleton>
  // @ts-expect-error The region that is loading owns its name, not a placeholder inside it.
  const withLabel = <Skeleton aria-label="Loading" />
  // @ts-expect-error Skeleton owns aria-hidden="true" and forbids overriding it.
  const exposed = <Skeleton aria-hidden={false} />
  // @ts-expect-error The region that is loading owns its role, not a placeholder inside it.
  const withRole = <SkeletonText role="status" />
  // @ts-expect-error Skeleton owns its look; the caller sizes it with classes.
  const withStyle = <Skeleton style={{ background: 'red' }} />

  return { exposed, valid, withChildren, withLabel, withRole, withStyle }
}
