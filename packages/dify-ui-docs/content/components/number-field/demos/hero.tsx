import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import {
  NumberField,
  NumberFieldControls,
  NumberFieldDecrement,
  NumberFieldGroup,
  NumberFieldIncrement,
  NumberFieldInput,
} from '@langgenius/dify-ui/number-field'

export function NumberFieldHeroDemo() {
  return (
    <Field name="topK" className="w-full max-w-80">
      <FieldLabel>Top K</FieldLabel>
      <NumberField min={1} max={10} smallStep={1}>
        <NumberFieldGroup>
          <NumberFieldInput placeholder="e.g. 3" />
          <NumberFieldControls>
            <NumberFieldIncrement />
            <NumberFieldDecrement />
          </NumberFieldControls>
        </NumberFieldGroup>
      </NumberField>
      <FieldDescription>Chunks returned for each query, from 1 to 10.</FieldDescription>
    </Field>
  )
}
