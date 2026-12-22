import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import {
  PasswordField,
  PasswordFieldGroup,
  PasswordFieldInput,
  PasswordFieldToggle,
} from '@langgenius/dify-ui/password-field'

export function PasswordFieldSizesDemo() {
  return (
    <div className="grid w-full max-w-80 gap-3">
      <Field name="passwordSmall">
        <FieldLabel>Small</FieldLabel>
        <PasswordField>
          <PasswordFieldGroup size="sm">
            <PasswordFieldInput autoComplete="current-password" placeholder="Case-sensitive" />
            <PasswordFieldToggle aria-label="Show small password" />
          </PasswordFieldGroup>
        </PasswordField>
      </Field>
      <Field name="passwordMedium">
        <FieldLabel>Medium</FieldLabel>
        <PasswordField>
          <PasswordFieldGroup>
            <PasswordFieldInput autoComplete="current-password" placeholder="Case-sensitive" />
            <PasswordFieldToggle aria-label="Show medium password" />
          </PasswordFieldGroup>
        </PasswordField>
      </Field>
      <Field name="passwordLarge">
        <FieldLabel>Large</FieldLabel>
        <PasswordField>
          <PasswordFieldGroup size="lg">
            <PasswordFieldInput autoComplete="current-password" placeholder="Case-sensitive" />
            <PasswordFieldToggle aria-label="Show large password" />
          </PasswordFieldGroup>
        </PasswordField>
      </Field>
    </div>
  )
}
