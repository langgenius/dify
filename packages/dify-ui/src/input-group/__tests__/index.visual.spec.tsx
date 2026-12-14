import { InputGroup, InputGroupAddon, InputGroupInput } from '..'
import { describeVisual } from '../../../test-utils/visual-test'
import { Button } from '../../button'
import { Field, FieldError, FieldLabel } from '../../field'

describeVisual('input-group', {
  matrix: {
    width: 420,
    render: () => (
      <div className="grid gap-3">
        <Field name="prefix">
          <FieldLabel>Inline-start prefix</FieldLabel>
          <InputGroup>
            <InputGroupInput placeholder="github.com/langgenius/dify" />
            <InputGroupAddon align="inline-start" className="pe-0">
              https://
            </InputGroupAddon>
          </InputGroup>
        </Field>

        <Field name="bothAddons">
          <FieldLabel>Inline-start icon &amp; inline-end suffix</FieldLabel>
          <InputGroup>
            <InputGroupInput defaultValue="workflow-config" />
            <InputGroupAddon align="inline-start">
              <span
                aria-hidden="true"
                className="i-ri-search-line size-4 text-components-input-text-placeholder"
              />
            </InputGroupAddon>
            <InputGroupAddon align="inline-end">.json</InputGroupAddon>
          </InputGroup>
        </Field>

        <Field name="actionAddon">
          <FieldLabel>Inline-end button action (read-only)</FieldLabel>
          <InputGroup>
            <InputGroupInput readOnly defaultValue="sk-prod-9f8e7d6c5b" />
            <InputGroupAddon align="inline-end">
              <Button size="small" variant="tertiary">
                Copy
              </Button>
            </InputGroupAddon>
          </InputGroup>
        </Field>

        <Field name="invalidGroup" invalid>
          <FieldLabel>Invalid</FieldLabel>
          <InputGroup>
            <InputGroupInput defaultValue="invalid host" />
            <InputGroupAddon align="inline-start" className="pe-0">
              https://
            </InputGroupAddon>
          </InputGroup>
          <FieldError match>Please enter a valid host.</FieldError>
        </Field>

        <Field name="disabledGroup" disabled>
          <FieldLabel>Disabled</FieldLabel>
          <InputGroup>
            <InputGroupInput defaultValue="archived-index" />
            <InputGroupAddon align="inline-start">index/</InputGroupAddon>
            <InputGroupAddon align="inline-end">.db</InputGroupAddon>
          </InputGroup>
        </Field>
      </div>
    ),
  },
})
