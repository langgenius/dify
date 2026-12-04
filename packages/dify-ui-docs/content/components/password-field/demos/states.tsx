import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import {
  PasswordField,
  PasswordFieldInput,
  PasswordFieldToggle,
} from '@langgenius/dify-ui/password-field'

export function PasswordFieldStatesDemo() {
  return (
    <div className="flex w-full max-w-80 flex-col gap-4">
      <Field name="temporaryPassword">
        <FieldLabel>Temporary password</FieldLabel>
        <PasswordField>
          <PasswordFieldInput
            autoComplete="new-password"
            defaultValue="vX7q-2mLp-9tRw"
            placeholder="Letters, digits and symbols"
            readOnly
          />
          <PasswordFieldToggle aria-label="Show temporary password" />
        </PasswordField>
        <FieldDescription>Share it with the new member. It expires in 24 hours.</FieldDescription>
      </Field>
      <Field name="password" disabled>
        <FieldLabel>Password</FieldLabel>
        <PasswordField disabled>
          <PasswordFieldInput autoComplete="current-password" />
          <PasswordFieldToggle aria-label="Show password" />
        </PasswordField>
        <FieldDescription>Your workspace requires single sign-on.</FieldDescription>
      </Field>
    </div>
  )
}
