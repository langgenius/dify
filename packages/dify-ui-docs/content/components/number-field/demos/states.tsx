import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import {
  NumberField,
  NumberFieldControls,
  NumberFieldDecrement,
  NumberFieldGroup,
  NumberFieldIncrement,
  NumberFieldInput,
  NumberFieldUnit,
} from '@langgenius/dify-ui/number-field'

export function NumberFieldStatesDemo() {
  return (
    <div className="grid w-80 gap-3">
      <Field name="scoreThreshold" invalid>
        <FieldLabel>Score threshold</FieldLabel>
        <NumberField defaultValue={120} min={0} max={100}>
          <NumberFieldGroup>
            <NumberFieldInput />
            <NumberFieldUnit>%</NumberFieldUnit>
            <NumberFieldControls>
              <NumberFieldIncrement />
              <NumberFieldDecrement />
            </NumberFieldControls>
          </NumberFieldGroup>
        </NumberField>
        <FieldError match>Use a value from 0 to 100.</FieldError>
      </Field>
      <Field name="rateLimit">
        <FieldLabel>Rate limit</FieldLabel>
        <NumberField defaultValue={60} readOnly>
          <NumberFieldGroup>
            <NumberFieldInput />
            <NumberFieldUnit>requests/min</NumberFieldUnit>
            <NumberFieldControls>
              <NumberFieldIncrement />
              <NumberFieldDecrement />
            </NumberFieldControls>
          </NumberFieldGroup>
        </NumberField>
      </Field>
      <Field name="maxIterations">
        <FieldLabel>Max iterations</FieldLabel>
        <NumberField defaultValue={5} min={1} max={10} disabled>
          <NumberFieldGroup>
            <NumberFieldInput />
            <NumberFieldControls>
              <NumberFieldIncrement />
              <NumberFieldDecrement />
            </NumberFieldControls>
          </NumberFieldGroup>
        </NumberField>
      </Field>
    </div>
  )
}
