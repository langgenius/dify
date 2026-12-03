import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'

export function InputGroupValidationDemo() {
  return (
    <Form
      aria-label="Web app address"
      className="grid w-full max-w-80 gap-4"
      onFormSubmit={() => {}}
    >
      <Field name="subdomain">
        <FieldLabel>Web app address</FieldLabel>
        <InputGroup>
          <InputGroupInput
            required
            pattern="[a-z0-9\-]+"
            autoCapitalize="none"
            autoComplete="off"
            spellCheck={false}
          />
          <InputGroupAddon align="inline-end">.dify.app</InputGroupAddon>
        </InputGroup>
        <FieldDescription>Lowercase letters, numbers and hyphens.</FieldDescription>
        <FieldError match="valueMissing">Enter an address.</FieldError>
        <FieldError match="patternMismatch">
          Use lowercase letters, numbers and hyphens only.
        </FieldError>
      </Field>
      <div className="flex justify-end">
        <Button type="submit" variant="primary">
          Publish
        </Button>
      </div>
    </Form>
  )
}
