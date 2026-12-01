import type { ButtonProps } from '@langgenius/dify-ui/button'
import type { IconButtonProps } from '@langgenius/dify-ui/icon-button'
import type { InputGroupAddonProps } from '@langgenius/dify-ui/input-group'
import type { KbdProps } from '@langgenius/dify-ui/kbd'
import type { NumberFieldGroupProps } from '@langgenius/dify-ui/number-field'
import type { TextareaProps } from '@langgenius/dify-ui/textarea'
import type { NonNullableVariantProps } from '../variant-props'
import { Button } from '@langgenius/dify-ui/button'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { InputGroupAddon } from '@langgenius/dify-ui/input-group'
import { Kbd } from '@langgenius/dify-ui/kbd'
import {
  NumberFieldDecrement,
  NumberFieldGroup,
  NumberFieldIncrement,
  NumberFieldInput,
  NumberFieldUnit,
} from '@langgenius/dify-ui/number-field'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { cva } from 'class-variance-authority'
import { expectTypeOf } from 'vite-plus/test'

const sampleVariants = cva('base', {
  variants: {
    size: {
      small: 'sm',
      large: 'lg',
    },
    disabled: {
      true: 'opacity-50',
      false: '',
    },
  },
  defaultVariants: {
    size: 'small',
    disabled: false,
  },
})

type SampleProps = NonNullableVariantProps<typeof sampleVariants>

export function nonNullableVariantPropsContracts() {
  expectTypeOf<SampleProps['size']>().toEqualTypeOf<'small' | 'large' | undefined>()
  expectTypeOf<SampleProps['disabled']>().toEqualTypeOf<boolean | undefined>()
  expectTypeOf<ButtonProps['size']>().toEqualTypeOf<'small' | 'medium' | 'large' | undefined>()
  expectTypeOf<ButtonProps['tone']>().toEqualTypeOf<'default' | 'destructive' | undefined>()
  expectTypeOf<IconButtonProps['size']>().toEqualTypeOf<
    'xs' | 'sm' | 'md' | 'lg' | 'xl' | undefined
  >()
  expectTypeOf<InputGroupAddonProps['align']>().toEqualTypeOf<
    'inline-start' | 'inline-end' | undefined
  >()
  expectTypeOf<KbdProps['color']>().toEqualTypeOf<'gray' | 'white' | undefined>()
  expectTypeOf<KbdProps['disabled']>().toEqualTypeOf<boolean | undefined>()
  expectTypeOf<NumberFieldGroupProps['size']>().toEqualTypeOf<'medium' | 'large' | undefined>()
  expectTypeOf<TextareaProps['size']>().toEqualTypeOf<'small' | 'medium' | 'large' | undefined>()

  const validSample: SampleProps = { size: undefined, disabled: true }
  // @ts-expect-error NonNullableVariantProps strips null from string variants.
  const nullStringVariant: SampleProps = { size: null }
  // @ts-expect-error NonNullableVariantProps strips null from boolean variants.
  const nullBooleanVariant: SampleProps = { disabled: null }

  // @ts-expect-error Button variant does not accept null.
  const buttonVariant = <Button variant={null}>Save</Button>
  // @ts-expect-error Button size does not accept null.
  const buttonSize = <Button size={null}>Save</Button>
  // @ts-expect-error Button tone does not accept null.
  const buttonTone = <Button tone={null}>Save</Button>

  const iconButtonVariant = (
    // @ts-expect-error IconButton variant does not accept null.
    <IconButton aria-label="Close" variant={null}>
      <span />
    </IconButton>
  )
  const iconButtonSize = (
    // @ts-expect-error IconButton size does not accept null.
    <IconButton aria-label="Close" size={null}>
      <span />
    </IconButton>
  )
  const iconButtonTone = (
    // @ts-expect-error IconButton tone does not accept null.
    <IconButton aria-label="Close" tone={null}>
      <span />
    </IconButton>
  )

  // @ts-expect-error NumberFieldGroup size does not accept null.
  const numberGroup = <NumberFieldGroup size={null} />
  // @ts-expect-error NumberFieldInput size does not accept null.
  const numberInput = <NumberFieldInput size={null} />
  // @ts-expect-error NumberFieldUnit size does not accept null.
  const numberUnit = <NumberFieldUnit size={null} />
  // @ts-expect-error NumberFieldIncrement size does not accept null.
  const numberIncrement = <NumberFieldIncrement size={null} />
  // @ts-expect-error NumberFieldDecrement size does not accept null.
  const numberDecrement = <NumberFieldDecrement size={null} />

  // @ts-expect-error Kbd color does not accept null.
  const kbdColor = <Kbd color={null}>K</Kbd>
  // @ts-expect-error Kbd disabled does not accept null.
  const kbdDisabled = <Kbd disabled={null}>K</Kbd>

  // @ts-expect-error InputGroupAddon align does not accept null.
  const addonAlign = <InputGroupAddon align={null} />

  // @ts-expect-error Textarea size does not accept null.
  const textareaSize = <Textarea size={null} />

  return {
    validSample,
    nullStringVariant,
    nullBooleanVariant,
    buttonVariant,
    buttonSize,
    buttonTone,
    iconButtonVariant,
    iconButtonSize,
    iconButtonTone,
    numberGroup,
    numberInput,
    numberUnit,
    numberIncrement,
    numberDecrement,
    kbdColor,
    kbdDisabled,
    addonAlign,
    textareaSize,
  }
}
