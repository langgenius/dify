import { Field, FieldDescription, FieldItem, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Radio, RadioGroup } from '@langgenius/dify-ui/radio-group'

const retrievalModes = [
  {
    value: 'vector',
    label: 'Vector search',
    description: 'Finds chunks with a similar meaning to the query.',
  },
  {
    value: 'full-text',
    label: 'Full-text search',
    description: 'Matches the exact keywords in the query.',
  },
  {
    value: 'hybrid',
    label: 'Hybrid search',
    description: 'Runs both and reranks the combined results.',
  },
]

export function FieldsetRadioGroupDemo() {
  return (
    <Field name="retrievalMode" className="w-full max-w-96">
      <Fieldset
        render={<RadioGroup defaultValue="hybrid" />}
        className="flex-col items-stretch gap-3"
      >
        <FieldsetLegend className="pb-0.5">Retrieval setting</FieldsetLegend>
        {retrievalModes.map((mode) => (
          <FieldItem key={mode.value} className="grid-cols-[auto_1fr] gap-x-2.5 gap-y-0">
            <Radio value={mode.value} className="mt-1" />
            <FieldLabel>{mode.label}</FieldLabel>
            <FieldDescription className="col-start-2">{mode.description}</FieldDescription>
          </FieldItem>
        ))}
      </Fieldset>
    </Field>
  )
}
