import type { BadgeProps, BadgeSize, BadgeTone } from '@langgenius/dify-ui/badge'
import type * as React from 'react'
import { Badge } from '@langgenius/dify-ui/badge'
import { expectTypeOf } from 'vite-plus/test'

export function badgeTypeContracts(
  spanRef: React.Ref<HTMLSpanElement>,
  optionalTone?: BadgeTone,
  optionalSize?: BadgeSize,
) {
  expectTypeOf<BadgeTone>().toEqualTypeOf<
    'neutral' | 'accent' | 'success' | 'warning' | 'destructive' | 'on-surface'
  >()
  expectTypeOf<BadgeSize>().toEqualTypeOf<'xs' | 'sm' | 'md'>()
  expectTypeOf<BadgeProps['tone']>().toEqualTypeOf<BadgeTone | undefined>()
  expectTypeOf<BadgeProps['size']>().toEqualTypeOf<BadgeSize | undefined>()

  const valid = [
    <Badge key="default" ref={spanRef} className="ms-1" data-testid="badge">
      Beta
    </Badge>,
    <Badge key="accent" tone="accent" size="xs">
      New
    </Badge>,
    <Badge key="success" tone="success" size="sm">
      Active
    </Badge>,
    <Badge key="warning" tone="warning" size="md">
      Deprecated
    </Badge>,
    <Badge key="destructive" tone="destructive">
      Invalid
    </Badge>,
    <Badge key="on-surface" tone="on-surface" size="xs">
      21
    </Badge>,
    <Badge key="undefined" tone={undefined} size={undefined}>
      Default
    </Badge>,
    <Badge key="optional" tone={optionalTone} size={optionalSize}>
      Optional
    </Badge>,
    <Badge key="render" render={<div />}>
      Composed
    </Badge>,
  ]

  // @ts-expect-error Badge tone does not accept null.
  const nullTone = <Badge tone={null}>Beta</Badge>
  // @ts-expect-error Badge size does not accept null.
  const nullSize = <Badge size={null}>Beta</Badge>
  // @ts-expect-error Only defined Badge tones are allowed.
  const unsupportedTone = <Badge tone="info">Beta</Badge>
  // @ts-expect-error Only defined Badge sizes are allowed.
  const unsupportedSize = <Badge size="lg">Beta</Badge>

  return {
    nullSize,
    nullTone,
    unsupportedSize,
    unsupportedTone,
    valid,
  }
}
