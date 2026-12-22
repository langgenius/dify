import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import {
  PasswordField,
  PasswordFieldGroup,
  PasswordFieldInput,
  PasswordFieldToggle,
} from '@langgenius/dify-ui/password-field'

export function PasswordFieldStatesDemo() {
  return (
    <div className="flex w-full max-w-80 flex-col gap-4">
      <Field name="temporaryPassword">
        <FieldLabel>Temporary password</FieldLabel>
        <PasswordField>
          <PasswordFieldGroup>
            <PasswordFieldInput
              autoComplete="new-password"
              defaultValue="vX7q-2mLp-9tRw"
              placeholder="Letters, digits and symbols"
              readOnly
            />
            <PasswordFieldToggle aria-label="Show temporary password" />
          </PasswordFieldGroup>
        </PasswordField>
        <FieldDescription>Share it with the new member. It expires in 24 hours.</FieldDescription>
      </Field>
      <Field name="password" disabled>
        <FieldLabel>Password</FieldLabel>
        <PasswordField>
          <PasswordFieldGroup>
            <PasswordFieldInput autoComplete="current-password" />
            <PasswordFieldToggle aria-label="Show password" />
          </PasswordFieldGroup>
        </PasswordField>
        <FieldDescription>Your workspace requires single sign-on.</FieldDescription>
      </Field>
    </div>
  )
}
