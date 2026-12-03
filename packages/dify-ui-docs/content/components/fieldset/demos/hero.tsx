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
    <div className="w-full max-w-96 rounded-xl border border-divider-subtle bg-components-panel-bg p-5">
      <Field name="scopes">
        <Fieldset render={<CheckboxGroup defaultValue={['apps:run']} />} className="grid gap-3">
          <FieldsetLegend className="pb-0.5">API key scopes</FieldsetLegend>
          {scopes.map((scope) => (
            <FieldItem key={scope.value} className="grid-cols-[auto_1fr] gap-x-2.5 gap-y-0.5">
              <Checkbox value={scope.value} className="mt-0.5" />
              <FieldLabel>{scope.label}</FieldLabel>
              <FieldDescription className="col-start-2">{scope.description}</FieldDescription>
            </FieldItem>
          ))}
        </Fieldset>
      </Field>
    </div>
  )
}
