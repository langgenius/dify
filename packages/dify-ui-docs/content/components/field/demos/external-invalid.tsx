import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'
import * as React from 'react'

function getApiKeyError(value: string) {
  const trimmed = value.trim()
  if (!trimmed) return 'Enter an app API key.'
  if (trimmed.startsWith('app-legacy-'))
    return 'Legacy keys no longer work. Create a new key and paste it here.'
  if (!/^app-[a-z0-9-]+$/i.test(trimmed))
    return 'Enter a key starting with app-, using letters, digits or hyphens.'
  return null
}

export function FieldExternalInvalidDemo() {
  const [apiKey, setApiKey] = React.useState('app-legacy-7f3a9c')
  const errorMessage = getApiKeyError(apiKey)

  return (
    <Field name="apiKey" invalid={errorMessage !== null} className="w-full max-w-96">
      <FieldLabel>App API key</FieldLabel>
      <Input
        placeholder="app-…"
        value={apiKey}
        onValueChange={setApiKey}
        autoComplete="off"
        autoCapitalize="none"
        autoCorrect="off"
        spellCheck={false}
      />
      <FieldDescription>Find the key under API Access in the app.</FieldDescription>
      {errorMessage && <FieldError match>{errorMessage}</FieldError>}
    </Field>
  )
}
