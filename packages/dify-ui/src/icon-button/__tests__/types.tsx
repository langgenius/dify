import type { IconButtonProps } from '@langgenius/dify-ui/icon-button'
import type * as React from 'react'
import { IconButton, iconButtonVariants } from '@langgenius/dify-ui/icon-button'
import { expectTypeOf } from 'vite-plus/test'

export function iconButtonTypeContracts(
  optionalVariant?: IconButtonProps['variant'],
  optionalSize?: IconButtonProps['size'],
  optionalTone?: IconButtonProps['tone'],
) {
  expectTypeOf<IconButtonProps['variant']>().toEqualTypeOf<
    | 'default'
    | 'primary'
    | 'secondary'
    | 'secondary-accent'
    | 'tertiary'
    | 'ghost'
    | 'ghost-accent'
    | undefined
  >()
  expectTypeOf<IconButtonProps['tone']>().toEqualTypeOf<'default' | 'destructive' | undefined>()
  expectTypeOf<IconButtonProps['size']>().toEqualTypeOf<
    'xs' | 'sm' | 'md' | 'lg' | 'xl' | undefined
  >()
  expectTypeOf<IconButtonProps['children']>().toEqualTypeOf<React.ReactElement>()
  expectTypeOf(
    iconButtonVariants({ variant: 'default', size: 'md', tone: 'destructive' }),
  ).toEqualTypeOf<string>()

  const accessibleByLabel = (
    <IconButton aria-label="Close">
      <span />
    </IconButton>
  )
  const accessibleByLabelledBy = (
    <IconButton aria-labelledby="close-label">
      <span />
    </IconButton>
  )

  const validAppearances = [
    <IconButton key="default-destructive" aria-label="Delete" variant="default" tone="destructive">
      <span />
    </IconButton>,
    <IconButton key="primary-destructive" aria-label="Delete" variant="primary" tone="destructive">
      <span />
    </IconButton>,
    <IconButton
      key="secondary-destructive"
      aria-label="Delete"
      variant="secondary"
      tone="destructive"
    >
      <span />
    </IconButton>,
    <IconButton
      key="tertiary-destructive"
      aria-label="Delete"
      variant="tertiary"
      tone="destructive"
    >
      <span />
    </IconButton>,
    <IconButton key="ghost-destructive" aria-label="Delete" variant="ghost" tone="destructive">
      <span />
    </IconButton>,
    <IconButton key="secondary-accent" aria-label="Highlight" variant="secondary-accent">
      <span />
    </IconButton>,
    <IconButton
      key="secondary-accent-default"
      aria-label="Highlight"
      variant="secondary-accent"
      tone="default"
    >
      <span />
    </IconButton>,
    <IconButton
      key="ghost-accent-undefined"
      aria-label="Highlight"
      variant="ghost-accent"
      tone={undefined}
    >
      <span />
    </IconButton>,
  ]

  const explicitUndefined = (
    <IconButton aria-label="Close" variant={undefined} size={undefined} tone={undefined}>
      <span />
    </IconButton>
  )
  const undefinedVariantWithDestructive = (
    <IconButton aria-label="Delete" variant={undefined} tone="destructive">
      <span />
    </IconButton>
  )
  const forwardedOptional = (
    <IconButton aria-label="Close" variant={optionalVariant} size={optionalSize}>
      <span />
    </IconButton>
  )
  const forwardedTone = (
    <IconButton aria-label="Close" variant="default" tone={optionalTone}>
      <span />
    </IconButton>
  )

  const missingAccessibleName = (
    // @ts-expect-error IconButton requires aria-label or aria-labelledby.
    <IconButton>
      <span />
    </IconButton>
  )
  const conflictingAccessibleNames = (
    // @ts-expect-error IconButton accepts only one accessible-name source.
    <IconButton aria-label="Close" aria-labelledby="close-label">
      <span />
    </IconButton>
  )

  const invalidSecondaryAccentDestructive = (
    // @ts-expect-error secondary-accent has no destructive visual definition.
    <IconButton aria-label="Delete" variant="secondary-accent" tone="destructive">
      <span />
    </IconButton>
  )
  const invalidGhostAccentDestructive = (
    // @ts-expect-error ghost-accent has no destructive visual definition.
    <IconButton aria-label="Delete" variant="ghost-accent" tone="destructive">
      <span />
    </IconButton>
  )

  const nullVariant = (
    // @ts-expect-error IconButton variant does not accept null.
    <IconButton aria-label="Close" variant={null}>
      <span />
    </IconButton>
  )
  const nullSize = (
    // @ts-expect-error IconButton size does not accept null.
    <IconButton aria-label="Close" size={null}>
      <span />
    </IconButton>
  )
  const nullTone = (
    // @ts-expect-error IconButton tone does not accept null.
    <IconButton aria-label="Close" tone={null}>
      <span />
    </IconButton>
  )

  // @ts-expect-error IconButton requires a single ReactElement glyph child.
  const missingChildren = <IconButton aria-label="Close" />
  // @ts-expect-error IconButton does not accept plain text children.
  const textChildren = <IconButton aria-label="Close">Close</IconButton>
  const multipleChildren = (
    // @ts-expect-error IconButton accepts exactly one ReactElement child.
    <IconButton aria-label="Close">
      <span />
      <span />
    </IconButton>
  )
  // @ts-expect-error IconButton does not accept null children.
  const nullChildren = <IconButton aria-label="Close">{null}</IconButton>

  return {
    accessibleByLabel,
    accessibleByLabelledBy,
    validAppearances,
    explicitUndefined,
    undefinedVariantWithDestructive,
    forwardedOptional,
    forwardedTone,
    missingAccessibleName,
    conflictingAccessibleNames,
    invalidSecondaryAccentDestructive,
    invalidGhostAccentDestructive,
    nullVariant,
    nullSize,
    nullTone,
    missingChildren,
    textChildren,
    multipleChildren,
    nullChildren,
  }
}
