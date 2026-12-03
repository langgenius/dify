import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import {
  NumberField,
  NumberFieldControls,
  NumberFieldDecrement,
  NumberFieldGroup,
  NumberFieldIncrement,
  NumberFieldInput,
} from '@langgenius/dify-ui/number-field'

export function NumberFieldValidationDemo() {
  return (
    <Form aria-label="Retrieval settings" className="grid w-80 gap-4" onFormSubmit={() => {}}>
      <Field name="chunkSize">
        <FieldLabel>Maximum chunk length</FieldLabel>
        <NumberField required min={100} max={4000}>
          <NumberFieldGroup>
            <NumberFieldInput placeholder="e.g. 1024" />
            <NumberFieldControls>
              <NumberFieldIncrement />
              <NumberFieldDecrement />
            </NumberFieldControls>
          </NumberFieldGroup>
        </NumberField>
        <FieldDescription>Characters per chunk, from 100 to 4000.</FieldDescription>
        <FieldError match="valueMissing">Maximum chunk length is required.</FieldError>
      </Field>
      <div className="flex justify-end">
        <Button type="submit" variant="primary">
          Save
        </Button>
      </div>
    </Form>
  )
}
