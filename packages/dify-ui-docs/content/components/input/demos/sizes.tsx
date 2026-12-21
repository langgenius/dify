import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'

export function InputSizesDemo() {
  return (
    <div className="grid w-full max-w-80 gap-3">
      <Field name="nameSmall">
        <FieldLabel>Small</FieldLabel>
        <Input size="sm" placeholder="Workspace name" />
      </Field>
      <Field name="nameMedium">
        <FieldLabel>Medium</FieldLabel>
        <Input placeholder="Workspace name" />
      </Field>
      <Field name="nameLarge">
        <FieldLabel>Large</FieldLabel>
        <Input size="lg" placeholder="Workspace name" />
      </Field>
    </div>
  )
}
