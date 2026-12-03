import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'

export function FieldConstraintsDemo() {
  return (
    <Field name="appName" validationMode="onBlur" className="w-80">
      <FieldLabel>App name</FieldLabel>
      <Input required minLength={3} maxLength={40} defaultValue="AI" autoComplete="off" />
      <FieldDescription>
        3 to 40 characters. Shown in the app list and the web app header.
      </FieldDescription>
      <FieldError match="valueMissing">Enter an app name.</FieldError>
      <FieldError match="tooShort">Use at least 3 characters.</FieldError>
    </Field>
  )
}
