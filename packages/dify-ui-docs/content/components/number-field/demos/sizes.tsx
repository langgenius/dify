import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import {
  NumberField,
  NumberFieldControls,
  NumberFieldDecrement,
  NumberFieldGroup,
  NumberFieldIncrement,
  NumberFieldInput,
  NumberFieldUnit,
} from '@langgenius/dify-ui/number-field'

export function NumberFieldSizesDemo() {
  return (
    <div className="grid w-80 gap-3">
      <Field name="timeout">
        <FieldLabel>Request timeout</FieldLabel>
        <NumberField defaultValue={30} min={1} max={600}>
          <NumberFieldGroup>
            <NumberFieldInput />
            <NumberFieldUnit>seconds</NumberFieldUnit>
            <NumberFieldControls>
              <NumberFieldIncrement />
              <NumberFieldDecrement />
            </NumberFieldControls>
          </NumberFieldGroup>
        </NumberField>
        <FieldDescription>From 1 to 600 seconds.</FieldDescription>
      </Field>
      <Field name="maxTokens">
        <FieldLabel>Max tokens</FieldLabel>
        <NumberField defaultValue={512} min={1} max={4096} step={32}>
          <NumberFieldGroup size="large">
            <NumberFieldInput size="large" />
            <NumberFieldUnit size="large">tokens</NumberFieldUnit>
            <NumberFieldControls>
              <NumberFieldIncrement size="large" />
              <NumberFieldDecrement size="large" />
            </NumberFieldControls>
          </NumberFieldGroup>
        </NumberField>
        <FieldDescription>Up to 4,096 tokens per response.</FieldDescription>
      </Field>
    </div>
  )
}
