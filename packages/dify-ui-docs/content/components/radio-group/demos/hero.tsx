import { Field, FieldItem, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Radio, RadioGroup } from '@langgenius/dify-ui/radio-group'

const retrievalMethods = [
  { label: 'Vector search', value: 'semantic_search' },
  { label: 'Full-text search', value: 'full_text_search' },
  { label: 'Hybrid search', value: 'hybrid_search' },
]

export function RadioGroupHeroDemo() {
  return (
    <Field name="retrievalMethod" className="w-full max-w-80">
      <Fieldset
        render={<RadioGroup defaultValue="hybrid_search" className="flex-col items-start gap-1" />}
      >
        <FieldsetLegend>Retrieval method</FieldsetLegend>
        {retrievalMethods.map((method) => (
          <FieldItem key={method.value}>
            <FieldLabel className="flex items-start gap-2">
              <Radio value={method.value} className="mt-0.5" />
              {method.label}
            </FieldLabel>
          </FieldItem>
        ))}
      </Fieldset>
    </Field>
  )
}
