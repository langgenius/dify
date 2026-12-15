import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Textarea } from '@langgenius/dify-ui/textarea'

export function TextareaSizesDemo() {
  return (
    <div className="grid w-full max-w-80 gap-3">
      <Field name="noteSmall">
        <FieldLabel>Small</FieldLabel>
        <Textarea size="small" placeholder="Add a note for reviewers…" />
      </Field>
      <Field name="noteMedium">
        <FieldLabel>Medium</FieldLabel>
        <Textarea placeholder="Add a note for reviewers…" />
      </Field>
      <Field name="noteLarge">
        <FieldLabel>Large</FieldLabel>
        <Textarea size="large" placeholder="Add a note for reviewers…" />
      </Field>
    </div>
  )
}
