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
    <div className="grid w-full max-w-80 gap-3">
      <Field name="timeout">
        <div className="flex items-baseline justify-between gap-2">
          <FieldLabel>Request timeout</FieldLabel>
          <span aria-hidden="true" className="system-xs-regular text-text-tertiary">
            md
          </span>
        </div>
        <NumberField defaultValue={30} min={1} max={600} smallStep={1}>
          <NumberFieldGroup>
            <NumberFieldInput placeholder="e.g. 30" />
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
        <div className="flex items-baseline justify-between gap-2">
          <FieldLabel>Max tokens</FieldLabel>
          <span aria-hidden="true" className="system-xs-regular text-text-tertiary">
            lg
          </span>
        </div>
        <NumberField defaultValue={512} min={1} max={4096} step={32} smallStep={32}>
          <NumberFieldGroup size="lg">
            <NumberFieldInput size="lg" placeholder="e.g. 512" />
            <NumberFieldUnit size="lg">tokens</NumberFieldUnit>
            <NumberFieldControls>
              <NumberFieldIncrement size="lg" />
              <NumberFieldDecrement size="lg" />
            </NumberFieldControls>
          </NumberFieldGroup>
        </NumberField>
        <FieldDescription>Up to 4,096 tokens per response.</FieldDescription>
      </Field>
    </div>
  )
}
