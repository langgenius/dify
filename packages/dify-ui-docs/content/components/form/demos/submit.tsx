import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { CheckboxGroup } from '@langgenius/dify-ui/checkbox-group'
import {
  Field,
  FieldDescription,
  FieldError,
  FieldItem,
  FieldLabel,
} from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import * as React from 'react'

type ApiKeyValues = {
  name: string
  scopes: string[]
}

const scopes = [
  { label: 'Run apps', value: 'apps:run' },
  { label: 'Read conversations', value: 'conversations:read' },
  { label: 'Manage knowledge', value: 'datasets:write' },
]

export function FormSubmitDemo() {
  const [submitted, setSubmitted] = React.useState<ApiKeyValues>()

  return (
    <div className="grid w-full max-w-96 gap-4">
      <Form<ApiKeyValues>
        aria-label="Create API key"
        className="grid gap-4"
        onSubmitCapture={() => setSubmitted(undefined)}
        onFormSubmit={(values) => setSubmitted(values)}
      >
        <Field name="name">
          <FieldLabel>Key name</FieldLabel>
          <Input required autoComplete="off" placeholder="e.g. Production runner" />
          <FieldDescription>Only visible to workspace admins.</FieldDescription>
          <FieldError match="valueMissing">Enter a key name.</FieldError>
        </Field>
        <Field
          name="scopes"
          validate={(value) =>
            Array.isArray(value) && value.length > 0 ? null : 'Choose at least one scope.'
          }
        >
          <Fieldset render={<CheckboxGroup defaultValue={[]} />} className="grid gap-1.5">
            <FieldsetLegend>Scopes</FieldsetLegend>
            {scopes.map((scope) => (
              <FieldItem key={scope.value}>
                <FieldLabel className="flex items-center gap-2">
                  <Checkbox value={scope.value} />
                  {scope.label}
                </FieldLabel>
              </FieldItem>
            ))}
          </Fieldset>
          <FieldError />
        </Field>
        <div className="flex justify-end">
          <Button type="submit" variant="primary">
            Create key
          </Button>
        </div>
      </Form>
      {submitted && (
        <output className="rounded-lg bg-background-section p-3 font-mono system-xs-regular wrap-break-word whitespace-pre-wrap text-text-secondary">
          {JSON.stringify(submitted, null, 2)}
        </output>
      )}
    </div>
  )
}
