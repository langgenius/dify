import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import {
  NumberField,
  NumberFieldControls,
  NumberFieldDecrement,
  NumberFieldGroup,
  NumberFieldIncrement,
  NumberFieldInput,
  NumberFieldUnit,
} from '@langgenius/dify-ui/number-field'
import * as React from 'react'

export function NumberFieldStatesDemo() {
  const [threshold, setThreshold] = React.useState<number | null>(120)
  const invalidThreshold = threshold === null || threshold < 0 || threshold > 100

  return (
    <div className="grid w-full max-w-80 gap-3">
      <Field name="scoreThreshold" invalid={invalidThreshold}>
        <FieldLabel>Score threshold</FieldLabel>
        <NumberField value={threshold} onValueChange={setThreshold} min={0} max={100} smallStep={1}>
          <NumberFieldGroup>
            <NumberFieldInput placeholder="e.g. 80" />
            <NumberFieldUnit>%</NumberFieldUnit>
            <NumberFieldControls>
              <NumberFieldIncrement />
              <NumberFieldDecrement />
            </NumberFieldControls>
          </NumberFieldGroup>
        </NumberField>
        <FieldDescription>Minimum match percentage, from 0 to 100%.</FieldDescription>
        {invalidThreshold && <FieldError match>Use a percentage from 0 to 100.</FieldError>}
      </Field>
      <Field name="rateLimit">
        <FieldLabel>Rate limit</FieldLabel>
        <NumberField defaultValue={60} smallStep={1} readOnly>
          <NumberFieldGroup>
            <NumberFieldInput />
            <NumberFieldUnit>requests/min</NumberFieldUnit>
            <NumberFieldControls>
              <NumberFieldIncrement />
              <NumberFieldDecrement />
            </NumberFieldControls>
          </NumberFieldGroup>
        </NumberField>
        <FieldDescription>Workspace quota in requests per minute (read-only).</FieldDescription>
      </Field>
      <Field name="maxIterations" disabled>
        <FieldLabel>Max iterations</FieldLabel>
        <NumberField defaultValue={5} min={1} max={10} smallStep={1}>
          <NumberFieldGroup>
            <NumberFieldInput />
            <NumberFieldControls>
              <NumberFieldIncrement />
              <NumberFieldDecrement />
            </NumberFieldControls>
          </NumberFieldGroup>
        </NumberField>
        <FieldDescription>Managed by the workspace owner.</FieldDescription>
      </Field>
    </div>
  )
}
