import { Input } from '..'
import { describeVisual } from '../../../test-utils/visual-test'
import { Field, FieldError, FieldLabel } from '../../field'

describeVisual('input', {
  states: {
    width: 400,
    render: () => (
      <div className="grid gap-3">
        <Field name="placeholder">
          <FieldLabel>Default / Placeholder</FieldLabel>
          <Input placeholder="Search datasets..." />
        </Field>

        <Field name="filled">
          <FieldLabel>Filled</FieldLabel>
          <Input defaultValue="Customer knowledge base" />
        </Field>

        <Field name="invalid" invalid>
          <FieldLabel>Invalid</FieldLabel>
          <Input defaultValue="github.com/langgenius" />
          <FieldError match>Enter a full URL including https://.</FieldError>
        </Field>

        <Field name="disabled" disabled>
          <FieldLabel>Disabled</FieldLabel>
          <Input defaultValue="Read-only disabled value" />
        </Field>

        <Field name="readonly">
          <FieldLabel>Read-only</FieldLabel>
          <Input readOnly defaultValue="https://api.example.com/v1" />
        </Field>
      </div>
    ),
  },
})
