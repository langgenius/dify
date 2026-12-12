import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'

export function CheckboxReadOnlyDemo() {
  return (
    <Field name="requireCitations" className="w-full max-w-80">
      <FieldLabel className="flex items-start gap-2">
        <Checkbox defaultChecked readOnly className="mt-0.5" />
        Require source citations in published replies
      </FieldLabel>
      <FieldDescription className="ps-6">
        Locked by workspace policy. Focusable and submitted with the form, but cannot be toggled.
      </FieldDescription>
    </Field>
  )
}
