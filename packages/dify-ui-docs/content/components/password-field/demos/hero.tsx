import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import {
  PasswordField,
  PasswordFieldInput,
  PasswordFieldToggle,
} from '@langgenius/dify-ui/password-field'

export function PasswordFieldHeroDemo() {
  return (
    <Field name="password" className="w-full max-w-80">
      <FieldLabel>Password</FieldLabel>
      <PasswordField>
        <PasswordFieldInput autoComplete="current-password" placeholder="Case-sensitive" />
        <PasswordFieldToggle aria-label="Show password" />
      </PasswordField>
    </Field>
  )
}
