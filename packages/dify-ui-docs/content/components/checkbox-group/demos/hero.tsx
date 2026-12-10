import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { CheckboxGroup } from '@langgenius/dify-ui/checkbox-group'
import { Field, FieldDescription, FieldItem, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'

const fileTypes = [
  { value: 'markdown', label: 'Markdown' },
  { value: 'pdf', label: 'PDF' },
  { value: 'html', label: 'HTML' },
  { value: 'docx', label: 'DOCX' },
]

export function CheckboxGroupHeroDemo() {
  return (
    <Field name="allowedFileTypes" className="w-full max-w-80">
      <Fieldset
        render={<CheckboxGroup defaultValue={['markdown', 'pdf']} className="grid gap-1" />}
      >
        <FieldsetLegend>Allowed file types</FieldsetLegend>
        {fileTypes.map((fileType) => (
          <FieldItem key={fileType.value}>
            <FieldLabel className="flex items-center gap-2">
              <Checkbox value={fileType.value} />
              {fileType.label}
            </FieldLabel>
          </FieldItem>
        ))}
      </Fieldset>
      <FieldDescription>Uploads of other types are rejected.</FieldDescription>
    </Field>
  )
}
