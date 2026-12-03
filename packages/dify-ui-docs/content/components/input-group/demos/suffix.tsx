import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'

export function InputGroupSuffixDemo() {
  return (
    <Field name="timeout" className="w-56">
      <FieldLabel>Request timeout</FieldLabel>
      <InputGroup>
        <InputGroupInput type="number" min={1} max={600} defaultValue={60} />
        <InputGroupAddon align="inline-end">seconds</InputGroupAddon>
      </InputGroup>
      <FieldDescription>Between 1 and 600 seconds.</FieldDescription>
    </Field>
  )
}
