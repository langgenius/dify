import { Alert, AlertDescription } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import * as React from 'react'

type CredentialValues = {
  baseUrl: string
  apiKey: string
}

async function saveCredentials(values: CredentialValues) {
  await new Promise((resolve) => setTimeout(resolve, 800))
  if (!values.apiKey.startsWith('sk-')) return { code: 'invalid_api_key' as const }
  return { code: 'ok' as const }
}

export function FormServerErrorsDemo() {
  const [errors, setErrors] = React.useState<Record<string, string>>({})
  const [status, setStatus] = React.useState<'idle' | 'saving' | 'saved' | 'failed'>('idle')

  async function submit(values: CredentialValues) {
    if (status === 'saving') return
    setStatus('saving')
    try {
      const result = await saveCredentials(values)
      if (result.code === 'invalid_api_key') {
        setErrors({ apiKey: 'OpenAI rejected this key. Check that it is active.' })
        setStatus('idle')
        return
      }
      setErrors({})
      setStatus('saved')
    } catch {
      setStatus('failed')
    }
  }

  return (
    <Form<CredentialValues>
      aria-label="OpenAI credentials"
      className="grid w-full max-w-96 gap-5 rounded-xl border border-divider-subtle bg-components-panel-bg p-5"
      errors={errors}
      onChange={() => {
        if (status === 'saved') setStatus('idle')
      }}
      onFormSubmit={(values) => void submit(values)}
    >
      <Field name="baseUrl">
        <FieldLabel>API base URL</FieldLabel>
        <Input
          type="url"
          required
          defaultValue="https://api.openai.com/v1"
          autoComplete="off"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
        />
        <FieldError match="valueMissing">Enter the API base URL.</FieldError>
        <FieldError match="typeMismatch">Enter a full URL, starting with https://.</FieldError>
      </Field>
      <Field name="apiKey" validate={(value) => (value ? null : 'Enter an API key.')}>
        <FieldLabel>API key</FieldLabel>
        <Input
          defaultValue="openai-key-2291"
          autoComplete="off"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
        />
        <FieldDescription>Keys start with sk-.</FieldDescription>
        <FieldError />
      </Field>
      {status === 'failed' && (
        <Alert type="error">
          <AlertDescription>Could not save the credentials. Try again.</AlertDescription>
        </Alert>
      )}
      <div className="flex items-center justify-between gap-3 border-t border-divider-subtle pt-4">
        <span role="status" className="system-xs-regular text-text-success">
          {status === 'saved' ? 'Credentials saved' : ''}
        </span>
        <Button type="submit" variant="primary" loading={status === 'saving'}>
          Save
        </Button>
      </div>
    </Form>
  )
}
