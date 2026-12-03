import { Field, FieldDescription, FieldItem, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Radio, RadioGroup } from '@langgenius/dify-ui/radio-group'

export function FieldsetDisabledDemo() {
  return (
    <Field name="indexingTechnique" className="w-96">
      <Fieldset
        render={<RadioGroup defaultValue="economical" disabled />}
        className="flex-col items-start gap-2"
      >
        <FieldsetLegend>Index method</FieldsetLegend>
        <FieldItem>
          <FieldLabel className="flex items-center gap-2">
            <Radio value="high-quality" />
            High quality
          </FieldLabel>
        </FieldItem>
        <FieldItem>
          <FieldLabel className="flex items-center gap-2">
            <Radio value="economical" />
            Economical
          </FieldLabel>
        </FieldItem>
      </Fieldset>
      <FieldDescription>
        The index method is fixed once a document is embedded with the economical method.
      </FieldDescription>
    </Field>
  )
}
