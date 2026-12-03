import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Textarea } from '@langgenius/dify-ui/textarea'

export function TextareaValidationDemo() {
  return (
    <Form aria-label="Knowledge base settings" className="grid w-80 gap-4" onFormSubmit={() => {}}>
      <Field name="description">
        <FieldLabel>Description</FieldLabel>
        <Textarea
          required
          minLength={20}
          placeholder="Describe what this knowledge base contains…"
        />
        <FieldDescription>Shown to teammates when they choose a knowledge source.</FieldDescription>
        <FieldError match="valueMissing">Description is required.</FieldError>
        <FieldError match="tooShort">Use at least 20 characters.</FieldError>
      </Field>
      <div className="flex justify-end">
        <Button type="submit" variant="primary">
          Save
        </Button>
      </div>
    </Form>
  )
}
