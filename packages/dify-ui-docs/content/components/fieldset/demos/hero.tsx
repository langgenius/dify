import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { CheckboxGroup } from '@langgenius/dify-ui/checkbox-group'
import { Field, FieldItem, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'

const scopes = [
  { label: 'Run apps', value: 'apps:run' },
  { label: 'Read conversations', value: 'conversations:read' },
  { label: 'Manage knowledge', value: 'datasets:write' },
]

export function FieldsetHeroDemo() {
  return (
    <Field name="scopes" className="w-72">
      <Fieldset render={<CheckboxGroup defaultValue={['apps:run']} />} className="grid gap-2">
        <FieldsetLegend>API key scopes</FieldsetLegend>
        {scopes.map((scope) => (
          <FieldItem key={scope.value}>
            <FieldLabel className="flex items-center gap-2">
              <Checkbox value={scope.value} />
              {scope.label}
            </FieldLabel>
          </FieldItem>
        ))}
      </Fieldset>
    </Field>
  )
}
