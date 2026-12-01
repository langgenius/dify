import type { ButtonProps } from '@langgenius/dify-ui/button'
import type { IconButtonProps } from '@langgenius/dify-ui/icon-button'
import type { InputGroupAddonProps } from '@langgenius/dify-ui/input-group'
import type { KbdColor, KbdProps } from '@langgenius/dify-ui/kbd'
import type { NumberFieldGroupProps, NumberFieldSize } from '@langgenius/dify-ui/number-field'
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

export function nonNullableVariantPropsContracts(
  optionalButtonSize?: ButtonProps['size'],
  optionalIconButtonSize?: IconButtonProps['size'],
  optionalNumberFieldSize?: NumberFieldSize,
  optionalKbdColor?: KbdColor,
  optionalTextareaSize?: TextareaProps['size'],
) {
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
  const validBooleanUndefinedSample: SampleProps = { disabled: undefined }
  // @ts-expect-error NonNullableVariantProps strips null from string variants.
  const nullStringVariant: SampleProps = { size: null }
  // @ts-expect-error NonNullableVariantProps strips null from boolean variants.
  const nullBooleanVariant: SampleProps = { disabled: null }

  const buttonUndefined = (
    <Button variant={undefined} size={undefined} tone={undefined}>
      Save
    </Button>
  )
  const buttonForwardedSize = <Button size={optionalButtonSize}>Save</Button>
  // @ts-expect-error Button variant does not accept null.
  const buttonVariant = <Button variant={null}>Save</Button>
  // @ts-expect-error Button size does not accept null.
  const buttonSize = <Button size={null}>Save</Button>
  // @ts-expect-error Button tone does not accept null.
  const buttonTone = <Button tone={null}>Save</Button>

  const iconButtonUndefined = (
    <IconButton aria-label="Close" variant={undefined} size={undefined} tone={undefined}>
      <span />
    </IconButton>
  )
  const iconButtonForwardedSize = (
    <IconButton aria-label="Close" size={optionalIconButtonSize}>
      <span />
    </IconButton>
  )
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

  const numberGroupUndefined = <NumberFieldGroup size={undefined} />
  const numberGroupForwardedSize = <NumberFieldGroup size={optionalNumberFieldSize} />
  const numberInputUndefined = <NumberFieldInput size={undefined} />
  const numberUnitForwardedSize = <NumberFieldUnit size={optionalNumberFieldSize} />
  const numberIncrementUndefined = <NumberFieldIncrement size={undefined} />
  const numberDecrementForwardedSize = <NumberFieldDecrement size={optionalNumberFieldSize} />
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

  const kbdUndefined = (
    <Kbd color={undefined} disabled={undefined}>
      K
    </Kbd>
  )
  const kbdForwardedColor = <Kbd color={optionalKbdColor}>K</Kbd>
  // @ts-expect-error Kbd color does not accept null.
  const kbdColor = <Kbd color={null}>K</Kbd>
  // @ts-expect-error Kbd disabled does not accept null.
  const kbdDisabled = <Kbd disabled={null}>K</Kbd>

  const addonAlignUndefined = <InputGroupAddon align={undefined} />
  // @ts-expect-error InputGroupAddon align does not accept null.
  const addonAlign = <InputGroupAddon align={null} />

  const textareaUndefined = <Textarea size={undefined} />
  const textareaForwardedSize = <Textarea size={optionalTextareaSize} />
  // @ts-expect-error Textarea size does not accept null.
  const textareaSize = <Textarea size={null} />

  return {
    validSample,
    validBooleanUndefinedSample,
    nullStringVariant,
    nullBooleanVariant,
    buttonUndefined,
    buttonForwardedSize,
    buttonVariant,
    buttonSize,
    buttonTone,
    iconButtonUndefined,
    iconButtonForwardedSize,
    iconButtonVariant,
    iconButtonSize,
    iconButtonTone,
    numberGroupUndefined,
    numberGroupForwardedSize,
    numberInputUndefined,
    numberUnitForwardedSize,
    numberIncrementUndefined,
    numberDecrementForwardedSize,
    numberGroup,
    numberInput,
    numberUnit,
    numberIncrement,
    numberDecrement,
    kbdUndefined,
    kbdForwardedColor,
    kbdColor,
    kbdDisabled,
    addonAlignUndefined,
    addonAlign,
    textareaUndefined,
    textareaForwardedSize,
    textareaSize,
  }
}
