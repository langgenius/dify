import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { CheckboxGroup } from '@langgenius/dify-ui/checkbox-group'
import { Field, FieldDescription, FieldItem, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'

const scopes = [
  {
    label: 'Run apps',
    value: 'apps:run',
    description: 'Invoke published workflows and chatflows.',
  },
  {
    label: 'Read conversations',
    value: 'conversations:read',
    description: 'List messages, annotations and feedback logs.',
  },
  {
    label: 'Manage knowledge',
    value: 'datasets:write',
    description: 'Upload documents and edit indexed chunks.',
  },
]

export function FieldsetHeroDemo() {
  return (
    <Field name="scopes" className="w-full max-w-96">
      <Fieldset render={<CheckboxGroup defaultValue={['apps:run']} />} className="grid gap-3">
        <FieldsetLegend className="pb-0.5">API key scopes</FieldsetLegend>
        {scopes.map((scope) => (
          <FieldItem key={scope.value} className="grid-cols-[auto_1fr] gap-x-2.5 gap-y-0">
            <Checkbox value={scope.value} className="mt-1" />
            <FieldLabel>{scope.label}</FieldLabel>
            <FieldDescription className="col-start-2">{scope.description}</FieldDescription>
          </FieldItem>
        ))}
      </Fieldset>
    </Field>
  )
}
