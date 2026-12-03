import { Field, FieldDescription, FieldItem, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Radio, RadioGroup } from '@langgenius/dify-ui/radio-group'

export function FieldsetDisabledDemo() {
  return (
    <div className="w-full max-w-96 rounded-xl border border-divider-subtle bg-components-panel-bg p-5">
      <Field name="indexingTechnique" className="gap-2.5">
        <Fieldset
          render={<RadioGroup defaultValue="economical" disabled />}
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
    </div>
  )
}
