import { Alert, AlertDescription } from '@langgenius/dify-ui/alert'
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

async function createApiKey(values: ApiKeyValues) {
  await new Promise((resolve) => setTimeout(resolve, 1000))
  if (values.scopes.includes('datasets:write')) return { code: 'scope_forbidden' as const }
  return { code: 'ok' as const }
}

export function FormSubmitDemo() {
  const [errors, setErrors] = React.useState<Record<string, string>>({})
  const [status, setStatus] = React.useState<'idle' | 'creating' | 'failed'>('idle')
  const [created, setCreated] = React.useState<ApiKeyValues>()

  async function submit(values: ApiKeyValues) {
    if (status === 'creating') return
    setStatus('creating')
    try {
      const result = await createApiKey(values)
      if (result.code === 'scope_forbidden') {
        setErrors({ scopes: 'Only workspace admins can grant Manage knowledge.' })
        setStatus('idle')
        return
      }
      setErrors({})
      setStatus('idle')
      setCreated(values)
    } catch {
      setStatus('failed')
    }
  }

  return (
    <div className="grid w-80 gap-4">
      <Form<ApiKeyValues>
        aria-label="Create API key"
        className="grid gap-4"
        errors={errors}
        onFormSubmit={(values) => void submit(values)}
      >
        <Field name="name">
          <FieldLabel>Key name</FieldLabel>
          <Input required autoComplete="off" />
          <FieldDescription>Only visible to workspace admins.</FieldDescription>
          <FieldError match="valueMissing">Enter a key name.</FieldError>
        </Field>
        <Field
          name="scopes"
          validate={(value) =>
            Array.isArray(value) && value.length > 0 ? null : 'Choose at least one scope.'
          }
        >
          <Fieldset render={<CheckboxGroup defaultValue={[]} />} className="grid gap-2">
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
        {status === 'failed' && (
          <Alert type="error">
            <AlertDescription>Could not create the key. Try again.</AlertDescription>
          </Alert>
        )}
        <Button
          type="submit"
          variant="primary"
          loading={status === 'creating'}
          className="justify-self-end"
        >
          Create key
        </Button>
      </Form>
      {created && (
        <output className="rounded-lg bg-background-section p-3 font-mono system-xs-regular text-text-secondary">
          {JSON.stringify(created, null, 2)}
        </output>
      )}
    </div>
  )
}
