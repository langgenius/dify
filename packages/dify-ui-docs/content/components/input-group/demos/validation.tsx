import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'
import * as React from 'react'

type WebAppAddressValues = {
  subdomain: string
}

export function InputGroupValidationDemo() {
  const [published, setPublished] = React.useState<string | null>(null)

  return (
    <Form<WebAppAddressValues>
      aria-label="Web app address"
      className="grid w-full max-w-80 gap-4"
      onChange={() => {
        if (published) setPublished(null)
      }}
      onFormSubmit={(values) => setPublished(values.subdomain)}
    >
      <Field name="subdomain">
        <FieldLabel>Web app address</FieldLabel>
        <InputGroup>
          <InputGroupInput
            required
            placeholder="support-bot"
            pattern="[a-z0-9\-]+"
            autoCapitalize="none"
            autoComplete="off"
            autoCorrect="off"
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
      <div className="flex items-center justify-between gap-3">
        <span role="status" className="min-w-0 truncate system-xs-regular text-text-success">
          {published ? `Published at ${published}.dify.app` : ''}
        </span>
        <Button type="submit" variant="primary" className="shrink-0">
          Publish
        </Button>
      </div>
    </Form>
  )
}
