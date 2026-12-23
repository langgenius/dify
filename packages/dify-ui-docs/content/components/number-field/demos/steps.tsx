import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import {
  NumberField,
  NumberFieldControls,
  NumberFieldDecrement,
  NumberFieldGroup,
  NumberFieldIncrement,
  NumberFieldInput,
} from '@langgenius/dify-ui/number-field'

export function NumberFieldStepsDemo() {
  return (
    <Field name="temperature" className="w-full max-w-80">
      <FieldLabel>Temperature</FieldLabel>
      <NumberField
        defaultValue={0.7}
        min={0}
        max={2}
        step={0.1}
        smallStep={0.01}
        largeStep={0.5}
        allowWheelScrub
        format={{ maximumFractionDigits: 2 }}
      >
        <NumberFieldGroup>
          <NumberFieldInput placeholder="e.g. 0.7" />
          <NumberFieldControls>
            <NumberFieldIncrement />
            <NumberFieldDecrement />
          </NumberFieldControls>
        </NumberFieldGroup>
      </NumberField>
      <FieldDescription>From 0 to 2. Higher values make responses more varied.</FieldDescription>
    </Field>
  )
}
