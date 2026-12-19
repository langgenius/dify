import type {
  InputGroupAddonProps,
  InputGroupInputProps,
  InputGroupProps,
} from '@langgenius/dify-ui/input-group'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'
import { expectTypeOf } from 'vite-plus/test'

export function inputGroupTypeContracts(
  optionalAlign?: InputGroupAddonProps['align'],
  rootProps?: InputGroupProps,
) {
  expectTypeOf<InputGroupAddonProps['align']>().toEqualTypeOf<
    'inline-start' | 'inline-end' | undefined
  >()
  expectTypeOf<Extract<'render' | 'size', keyof InputGroupInputProps>>().toEqualTypeOf<never>()

  const composition = (
    <InputGroup {...rootProps}>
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
      <InputGroupAddon align={optionalAlign}>Forwarded</InputGroupAddon>
    </InputGroup>
  )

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

  return {
    composition,
    addonSize,
    nullAddonAlign,
    customInputRender,
    stringInputSize,
    numericInputSize,
  }
}
