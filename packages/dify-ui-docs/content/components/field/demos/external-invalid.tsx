import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'
import * as React from 'react'

export function FieldExternalInvalidDemo() {
  const [apiKey, setApiKey] = React.useState('app-legacy-7f3a9c')
  const legacyKey = apiKey.startsWith('app-legacy-')

  return (
    <div className="w-full max-w-96 rounded-xl border border-divider-subtle bg-components-panel-bg p-5">
      <Field name="apiKey" invalid={legacyKey}>
        <FieldLabel>App API key</FieldLabel>
        <Input
          value={apiKey}
          onValueChange={setApiKey}
          autoComplete="off"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
        />
        <FieldDescription>Find the key under API Access in the app.</FieldDescription>
        {legacyKey && (
          <FieldError match>
            Legacy keys no longer work. Create a new key and paste it here.
          </FieldError>
        )}
      </Field>
    </div>
  )
}
