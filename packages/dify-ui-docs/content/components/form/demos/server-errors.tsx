import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import * as React from 'react'

type CredentialValues = {
  baseUrl: string
  apiKey: string
}

function saveCredentials(values: CredentialValues, signal: AbortSignal) {
  return new Promise<{ code: 'invalid_api_key' | 'ok' }>((resolve, reject) => {
    const timer = setTimeout(() => {
      if (!values.apiKey.startsWith('sk-')) resolve({ code: 'invalid_api_key' })
      else resolve({ code: 'ok' })
    }, 800)

    signal.addEventListener(
      'abort',
      () => {
        clearTimeout(timer)
        reject(new DOMException('Aborted', 'AbortError'))
      },
      { once: true },
    )
  })
}

export function FormServerErrorsDemo() {
  const [errors, setErrors] = React.useState<Record<string, string>>({})
  const [status, setStatus] = React.useState<'idle' | 'saving' | 'saved'>('idle')
  const controllerRef = React.useRef<AbortController | null>(null)

  React.useEffect(() => () => controllerRef.current?.abort(), [])

  async function submit(values: CredentialValues) {
    if (status === 'saving') return
    controllerRef.current?.abort()
    const controller = new AbortController()
    controllerRef.current = controller
    setStatus('saving')
    try {
      const result = await saveCredentials(values, controller.signal)
      if (result.code === 'invalid_api_key') {
        setErrors({ apiKey: 'The provider rejected this key. Check that it is active.' })
        setStatus('idle')
        return
      }
      setErrors({})
      setStatus('saved')
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') return
      setStatus('idle')
    }
  }

  return (
    <Form<CredentialValues>
      aria-label="Model provider credentials"
      className="grid w-full max-w-96 gap-4"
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
          defaultValue="https://api.example.com/v1"
          placeholder="https://api.example.com/v1"
          autoComplete="off"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
        />
        <FieldError match="valueMissing">Enter the API base URL.</FieldError>
        <FieldError match="typeMismatch">
          Enter a valid URL, such as https://api.example.com/v1.
        </FieldError>
      </Field>
      <Field name="apiKey" validate={(value) => (value ? null : 'Enter an API key.')}>
        <FieldLabel>API key</FieldLabel>
        <Input
          defaultValue="provider-key-2291"
          placeholder="sk-…"
          autoComplete="off"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
        />
        <FieldDescription>Keys start with sk-.</FieldDescription>
        <FieldError />
      </Field>
      <div className="flex items-center justify-between gap-3">
        <span role="status" className="min-w-0 truncate system-xs-regular text-text-success">
          {status === 'saved' ? 'Credentials saved' : ''}
        </span>
        <Button type="submit" variant="primary" loading={status === 'saving'}>
          Save
        </Button>
      </div>
    </Form>
  )
}
