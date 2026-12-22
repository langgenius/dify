import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'

export function InputHeroDemo() {
  return (
    <Field name="appName" className="w-full max-w-80">
      <FieldLabel>App name</FieldLabel>
      <Input placeholder="e.g. Customer support bot" autoComplete="off" />
      <FieldDescription>Shown in the app list and on the published WebApp.</FieldDescription>
    </Field>
  )
}
