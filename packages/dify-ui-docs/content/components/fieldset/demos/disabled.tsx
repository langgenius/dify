import { Field, FieldDescription, FieldItem, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Radio, RadioGroup } from '@langgenius/dify-ui/radio-group'

export function FieldsetDisabledDemo() {
  return (
    <Field name="indexingTechnique" disabled className="w-full max-w-96 gap-2.5">
      <Fieldset
        render={<RadioGroup defaultValue="economical" />}
        className="flex-col items-start gap-2.5"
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
