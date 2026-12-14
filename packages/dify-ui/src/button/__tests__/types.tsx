import type { ButtonProps } from '@langgenius/dify-ui/button'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { expectTypeOf } from 'vite-plus/test'

export function buttonTypeContracts(
  optionalVariant?: ButtonProps['variant'],
  optionalSize?: ButtonProps['size'],
  optionalTone?: ButtonProps['tone'],
) {
  expectTypeOf<ButtonProps['variant']>().toEqualTypeOf<
    'primary' | 'secondary' | 'secondary-accent' | 'tertiary' | 'ghost' | 'ghost-accent' | undefined
  >()
  expectTypeOf<ButtonProps['tone']>().toEqualTypeOf<'default' | 'destructive' | undefined>()
  expectTypeOf<ButtonProps['size']>().toEqualTypeOf<'small' | 'medium' | 'large' | undefined>()
  expectTypeOf<ButtonProps['loading']>().toEqualTypeOf<boolean | undefined>()
  expectTypeOf<ButtonProps['focusableWhenDisabled']>().toEqualTypeOf<boolean | undefined>()
  expectTypeOf(
    buttonVariants({ variant: 'primary', size: 'small', tone: 'destructive' }),
  ).toEqualTypeOf<string>()

  const validAppearances = [
    <Button key="default">Default</Button>,
    <Button key="default-destructive" tone="destructive">
      Delete
    </Button>,
    <Button key="primary-default" variant="primary" tone="default">
      Save
    </Button>,
    <Button key="primary-destructive" variant="primary" tone="destructive">
      Delete
    </Button>,
    <Button key="secondary-destructive" variant="secondary" tone="destructive">
      Delete
    </Button>,
    <Button key="tertiary-destructive" variant="tertiary" tone="destructive">
      Delete
    </Button>,
    <Button key="ghost-destructive" variant="ghost" tone="destructive">
      Delete
    </Button>,
    <Button key="secondary-accent" variant="secondary-accent">
      Accent
    </Button>,
    <Button key="secondary-accent-default" variant="secondary-accent" tone="default">
      Accent
    </Button>,
    <Button key="secondary-accent-undefined" variant="secondary-accent" tone={undefined}>
      Accent
    </Button>,
    <Button key="ghost-accent" variant="ghost-accent">
      Accent
    </Button>,
    <Button key="ghost-accent-default" variant="ghost-accent" tone="default">
      Accent
    </Button>,
    <Button key="ghost-accent-undefined" variant="ghost-accent" tone={undefined}>
      Accent
    </Button>,
  ]

  const explicitUndefined = (
    <Button variant={undefined} size={undefined} tone={undefined}>
      Save
    </Button>
  )
  const undefinedVariantWithDestructive = (
    <Button variant={undefined} tone="destructive">
      Delete
    </Button>
  )
  const forwardedOptional = (
    <Button variant={optionalVariant} size={optionalSize}>
      Forwarded
    </Button>
  )
  const forwardedDestructiveTone = (
    <Button variant="primary" tone={optionalTone}>
      Forwarded tone
    </Button>
  )
  const loadingStates = [
    <Button key="loading" loading>
      Saving
    </Button>,
    <Button key="loading-unfocusable" loading focusableWhenDisabled={false}>
      Saving
    </Button>,
    <Button key="disabled-focusable" disabled focusableWhenDisabled>
      Unavailable
    </Button>,
  ]

  const invalidSecondaryAccentDestructive = (
    // @ts-expect-error secondary-accent has no destructive visual definition.
    <Button variant="secondary-accent" tone="destructive">
      Invalid
    </Button>
  )
  const invalidGhostAccentDestructive = (
    // @ts-expect-error ghost-accent has no destructive visual definition.
    <Button variant="ghost-accent" tone="destructive">
      Invalid
    </Button>
  )
  // @ts-expect-error Button variant does not accept null.
  const nullVariant = <Button variant={null}>Null variant</Button>
  // @ts-expect-error Button size does not accept null.
  const nullSize = <Button size={null}>Null size</Button>
  // @ts-expect-error Button tone does not accept null.
  const nullTone = <Button tone={null}>Null tone</Button>

  return {
    validAppearances,
    explicitUndefined,
    undefinedVariantWithDestructive,
    forwardedOptional,
    forwardedDestructiveTone,
    loadingStates,
    invalidSecondaryAccentDestructive,
    invalidGhostAccentDestructive,
    nullVariant,
    nullSize,
    nullTone,
  }
}
