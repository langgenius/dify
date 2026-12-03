import { Field, FieldDescription, FieldItem, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Radio, RadioGroup } from '@langgenius/dify-ui/radio-group'

export function RadioGroupDisabledDemo() {
  return (
    <Field name="parentMode">
      <Fieldset
        render={<RadioGroup defaultValue="paragraph" className="flex-col items-start gap-1" />}
      >
        <FieldsetLegend>Parent chunk</FieldsetLegend>
        <FieldItem>
          <FieldLabel className="flex items-center gap-2">
            <Radio value="paragraph" />
            Paragraph
          </FieldLabel>
        </FieldItem>
        <FieldItem disabled>
          <FieldLabel className="flex items-center gap-2">
            <Radio value="full-doc" />
            Full document
          </FieldLabel>
          <FieldDescription className="ps-6">
            Available for documents under 10,000 tokens.
          </FieldDescription>
        </FieldItem>
      </Fieldset>
    </Field>
  )
}
