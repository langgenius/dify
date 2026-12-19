import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'

export function InputGroupSizesDemo() {
  return (
    <div className="grid w-full max-w-80 gap-3">
      {(['sm', 'md', 'lg'] as const).map((size) => (
        <Field key={size} name={`search-${size}`}>
          <FieldLabel>{{ sm: 'Small', md: 'Medium', lg: 'Large' }[size]}</FieldLabel>
          <InputGroup size={size}>
            <InputGroupInput placeholder="Search apps" />
            <InputGroupAddon>
              <span
                className="i-ri-search-line size-4 text-components-input-text-placeholder"
                aria-hidden="true"
              />
            </InputGroupAddon>
          </InputGroup>
        </Field>
      ))}
    </div>
  )
}
