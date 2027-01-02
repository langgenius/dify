import type {
  InputGroupAddonProps,
  InputGroupButtonProps,
  InputGroupInputProps,
  InputGroupProps,
} from '@langgenius/dify-ui/input-group'
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from '@langgenius/dify-ui/input-group'
import { expectTypeOf } from 'vite-plus/test'

export function inputGroupTypeContracts(
  optionalAlign?: InputGroupAddonProps['align'],
  optionalSize?: InputGroupProps['size'],
  rootProps?: InputGroupProps,
) {
  expectTypeOf<InputGroupProps['size']>().toEqualTypeOf<'sm' | 'md' | 'lg' | undefined>()
  expectTypeOf<InputGroupAddonProps['align']>().toEqualTypeOf<
    'inline-start' | 'inline-end' | undefined
  >()
  expectTypeOf<Extract<'render' | 'size', keyof InputGroupInputProps>>().toEqualTypeOf<never>()
  expectTypeOf<Extract<'size', keyof InputGroupButtonProps>>().toEqualTypeOf<never>()

  const composition = (
    <InputGroup {...rootProps} size={optionalSize}>
      <InputGroupInput
        placeholder="example.com"
        className={(state) => (state.disabled ? 'opacity-50' : '')}
        onValueChange={(value) => {
          expectTypeOf(value).toEqualTypeOf<string>()
        }}
      />
      <InputGroupAddon align="inline-start">https://</InputGroupAddon>
      <InputGroupAddon align="inline-end">.com</InputGroupAddon>
      <InputGroupAddon align={undefined}>Optional</InputGroupAddon>
      <InputGroupAddon align={optionalAlign}>
        <InputGroupButton aria-label="Clear" variant="default" tone="destructive">
          <span aria-hidden="true" />
        </InputGroupButton>
        <InputGroupButton aria-labelledby="clear-label" variant="ghost-accent" tone={undefined}>
          <span aria-hidden="true" />
        </InputGroupButton>
      </InputGroupAddon>
    </InputGroup>
  )

  const undefinedGroupSize = <InputGroup size={undefined} />
  // @ts-expect-error InputGroup size does not accept null.
  const nullGroupSize = <InputGroup size={null} />
  // @ts-expect-error InputGroupAddon align does not accept null.
  const nullAddonAlign = <InputGroupAddon align={null}>@</InputGroupAddon>
  // @ts-expect-error InputGroupInput owns its native input element and forbids render.
  const customInputRender = <InputGroupInput render={<textarea />} />
  // @ts-expect-error InputGroup owns sizing, so InputGroupInput forbids string size.
  const stringInputSize = <InputGroupInput size="small" />
  // @ts-expect-error InputGroupInput omits HTML input numeric size as well.
  const numericInputSize = <InputGroupInput size={12} />

  // @ts-expect-error The group owns the size; addons follow it.
  const addonSize = <InputGroupAddon size="sm">@</InputGroupAddon>

  const buttonSize = (
    // @ts-expect-error The group owns the size; InputGroupButton follows it.
    <InputGroupButton aria-label="Clear" size="sm">
      <span aria-hidden="true" />
    </InputGroupButton>
  )
  const unnamedButton = (
    // @ts-expect-error InputGroupButton preserves IconButton's required accessible name.
    <InputGroupButton>
      <span aria-hidden="true" />
    </InputGroupButton>
  )
  const conflictingButtonNames = (
    // @ts-expect-error InputGroupButton preserves IconButton's mutually exclusive accessible names.
    <InputGroupButton aria-label="Clear" aria-labelledby="clear-label">
      <span aria-hidden="true" />
    </InputGroupButton>
  )
  const invalidButtonTone = (
    // @ts-expect-error InputGroupButton preserves IconButton's variant-tone union.
    <InputGroupButton aria-label="Clear" variant="secondary-accent" tone="destructive">
      <span aria-hidden="true" />
    </InputGroupButton>
  )

  return {
    composition,
    undefinedGroupSize,
    nullGroupSize,
    addonSize,
    buttonSize,
    unnamedButton,
    conflictingButtonNames,
    invalidButtonTone,
    nullAddonAlign,
    customInputRender,
    stringInputSize,
    numericInputSize,
  }
}
