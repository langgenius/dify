import { Field, FieldDescription, FieldItem, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Radio, RadioGroup } from '@langgenius/dify-ui/radio-group'

export function RadioGroupDisabledDemo() {
  return (
    <Field name="parentMode" className="w-full max-w-80">
      <Fieldset
        render={<RadioGroup defaultValue="paragraph" className="flex-col items-start gap-1" />}
      >
        <FieldsetLegend>Parent chunk</FieldsetLegend>
        <FieldItem>
          <FieldLabel className="flex items-start gap-2">
            <Radio value="paragraph" className="mt-0.5" />
            Paragraph
          </FieldLabel>
        </FieldItem>
        <FieldItem disabled>
          <FieldLabel className="flex items-start gap-2">
            <Radio value="full-doc" className="mt-0.5" />
            Full document
          </FieldLabel>
          <FieldDescription className="ps-6">
            Available for documents under 10,000 tokens.
          </FieldDescription>
        </FieldItem>
        <FieldItem>
          <FieldLabel className="flex items-start gap-2">
            <Radio value="section" className="mt-0.5" />
            Section heading
          </FieldLabel>
        </FieldItem>
      </Fieldset>
    </Field>
  )
}
