import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'

export function FieldConstraintsDemo() {
  return (
    <div className="w-full max-w-96 rounded-xl border border-divider-subtle bg-components-panel-bg p-5">
      <Field name="appName" validationMode="onBlur">
        <FieldLabel>App name</FieldLabel>
        <Input required minLength={3} maxLength={40} defaultValue="AI" autoComplete="off" />
        <FieldDescription>
          3 to 40 characters. Shown in the app list and the web app header.
        </FieldDescription>
        <FieldError match="valueMissing">Enter an app name.</FieldError>
        <FieldError match="tooShort">Use at least 3 characters.</FieldError>
      </Field>
    </div>
  )
}
