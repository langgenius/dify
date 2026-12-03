import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'

export function InputStatesDemo() {
  return (
    <div className="grid w-80 gap-3">
      <Field name="knowledgeBaseName">
        <FieldLabel>Knowledge base name</FieldLabel>
        <Input placeholder="e.g. Product FAQ…" autoComplete="off" />
      </Field>
      <Field name="repositoryUrl" invalid>
        <FieldLabel>Repository URL</FieldLabel>
        <Input
          type="url"
          defaultValue="github.com/langgenius"
          autoComplete="off"
          spellCheck={false}
        />
        <FieldError match>Enter a full URL including https://.</FieldError>
      </Field>
      <Field name="apiEndpoint">
        <FieldLabel>API endpoint</FieldLabel>
        <Input readOnly defaultValue="https://api.dify.ai/v1" />
      </Field>
      <Field name="workspaceOwner" disabled>
        <FieldLabel>Workspace owner</FieldLabel>
        <Input defaultValue="owner@example.com" />
      </Field>
    </div>
  )
}
