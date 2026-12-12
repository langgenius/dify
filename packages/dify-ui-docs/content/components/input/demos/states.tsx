import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'
import * as React from 'react'

function isValidHttpsUrl(value: string) {
  try {
    const url = new URL(value.trim())
    return url.protocol === 'https:' && Boolean(url.hostname)
  } catch {
    return false
  }
}

export function InputStatesDemo() {
  const [repositoryUrl, setRepositoryUrl] = React.useState('github.com/langgenius')
  const invalidUrl = !isValidHttpsUrl(repositoryUrl)

  return (
    <div className="grid w-full max-w-80 gap-3">
      <Field name="knowledgeBaseName">
        <FieldLabel>Knowledge base name</FieldLabel>
        <Input placeholder="e.g. Product FAQ…" autoComplete="off" />
      </Field>
      <Field name="repositoryUrl" invalid={invalidUrl}>
        <FieldLabel>Repository URL</FieldLabel>
        <Input
          type="url"
          placeholder="https://github.com/langgenius/dify"
          value={repositoryUrl}
          onValueChange={setRepositoryUrl}
          autoCapitalize="none"
          autoComplete="off"
          autoCorrect="off"
          spellCheck={false}
        />
        {invalidUrl && <FieldError match>Enter a full URL including https://.</FieldError>}
      </Field>
      <Field name="apiEndpoint">
        <FieldLabel>API endpoint</FieldLabel>
        <Input
          readOnly
          defaultValue="https://api.dify.ai/v1"
          placeholder="https://api.example.com/v1"
        />
      </Field>
      <Field name="workspaceOwner" disabled>
        <FieldLabel>Workspace owner</FieldLabel>
        <Input defaultValue="owner@example.com" placeholder="name@company.com" />
      </Field>
    </div>
  )
}
