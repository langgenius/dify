import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Textarea } from '@langgenius/dify-ui/textarea'

export function TextareaStatesDemo() {
  return (
    <div className="grid w-80 gap-3">
      <Field name="openingStatement" invalid>
        <FieldLabel>Opening statement</FieldLabel>
        <Textarea defaultValue="Hi!" />
        <FieldError match>Use at least 20 characters.</FieldError>
      </Field>
      <Field name="generatedSummary">
        <FieldLabel>Generated summary</FieldLabel>
        <Textarea readOnly defaultValue="Generated from the published workflow configuration." />
      </Field>
      <Field name="lockedInstructions" disabled>
        <FieldLabel>Instructions</FieldLabel>
        <Textarea defaultValue="Instructions are managed by the workspace owner." />
      </Field>
    </div>
  )
}
