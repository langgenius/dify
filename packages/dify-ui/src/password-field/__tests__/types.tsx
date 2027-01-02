import type {
  PasswordFieldGroupProps,
  PasswordFieldInputProps,
} from '@langgenius/dify-ui/password-field'
import {
  PasswordField,
  PasswordFieldGroup,
  PasswordFieldInput,
  PasswordFieldToggle,
} from '@langgenius/dify-ui/password-field'
import { expectTypeOf } from 'vite-plus/test'

export function passwordFieldTypeContracts(optionalSize?: PasswordFieldGroupProps['size']) {
  expectTypeOf<PasswordFieldGroupProps['size']>().toEqualTypeOf<'sm' | 'md' | 'lg' | undefined>()
  expectTypeOf<Extract<'size', keyof PasswordFieldInputProps>>().toEqualTypeOf<never>()

  const composition = (
    <PasswordField>
      <PasswordFieldGroup size={optionalSize}>
        <PasswordFieldInput autoComplete="new-password" />
        <PasswordFieldToggle aria-label="Show password" />
      </PasswordFieldGroup>
    </PasswordField>
  )
  const undefinedSize = <PasswordFieldGroup size={undefined} />
  // @ts-expect-error PasswordFieldGroup size does not accept null.
  const nullSize = <PasswordFieldGroup size={null} />
  // @ts-expect-error The group owns sizing, so PasswordFieldInput forbids string size.
  const stringInputSize = <PasswordFieldInput autoComplete="new-password" size="sm" />
  // @ts-expect-error PasswordFieldInput omits HTML input numeric size as well.
  const numericInputSize = <PasswordFieldInput autoComplete="new-password" size={12} />
  // @ts-expect-error The caller states whether the value is a current or a new credential.
  const withoutAutoComplete = <PasswordFieldInput />
  // @ts-expect-error The input type follows the toggle.
  const withType = <PasswordFieldInput autoComplete="new-password" type="text" />
  // @ts-expect-error The toggle is icon-only and needs an accessible name.
  const unnamedToggle = <PasswordFieldToggle />
  // @ts-expect-error The toggle owns its glyph.
  const toggleWithChildren = <PasswordFieldToggle aria-label="Show">Show</PasswordFieldToggle>

  return [
    composition,
    undefinedSize,
    nullSize,
    stringInputSize,
    numericInputSize,
    withoutAutoComplete,
    withType,
    unnamedToggle,
    toggleWithChildren,
  ]
}
