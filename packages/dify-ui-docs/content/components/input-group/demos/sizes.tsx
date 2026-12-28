import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'

export function InputGroupSizesDemo() {
  return (
    <div className="grid w-full max-w-80 gap-3">
      <Field name="searchSmall">
        <FieldLabel>Small</FieldLabel>
        <InputGroup size="sm">
          <InputGroupInput placeholder="Search apps" />
          <InputGroupAddon>
            <span
              className="i-ri-search-line size-4 text-components-input-text-placeholder"
              aria-hidden="true"
            />
          </InputGroupAddon>
        </InputGroup>
      </Field>
      <Field name="searchMedium">
        <FieldLabel>Medium</FieldLabel>
        <InputGroup>
          <InputGroupInput placeholder="Search apps" />
          <InputGroupAddon>
            <span
              className="i-ri-search-line size-4 text-components-input-text-placeholder"
              aria-hidden="true"
            />
          </InputGroupAddon>
        </InputGroup>
      </Field>
      <Field name="searchLarge">
        <FieldLabel>Large</FieldLabel>
        <InputGroup size="lg">
          <InputGroupInput placeholder="Search apps" />
          <InputGroupAddon>
            <span
              className="i-ri-search-line size-4 text-components-input-text-placeholder"
              aria-hidden="true"
            />
          </InputGroupAddon>
        </InputGroup>
      </Field>
    </div>
  )
}
