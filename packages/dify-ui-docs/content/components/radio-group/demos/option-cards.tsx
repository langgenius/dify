import { Field, FieldItem } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { RadioControl, RadioGroup, RadioItem } from '@langgenius/dify-ui/radio-group'
import * as React from 'react'

type IndexingTechnique = 'high_quality' | 'economy'

const techniques = [
  {
    value: 'high_quality',
    title: 'High quality',
    description: 'Embeds every chunk with the workspace embedding model.',
  },
  {
    value: 'economy',
    title: 'Economy',
    description: 'Builds a keyword index without spending tokens.',
  },
] satisfies Array<{ value: IndexingTechnique; title: string; description: string }>

export function RadioGroupOptionCardsDemo() {
  const id = React.useId()

  return (
    <Field name="indexingTechnique" className="w-full max-w-100">
      <Fieldset
        render={
          <RadioGroup<IndexingTechnique>
            defaultValue="high_quality"
            className="flex-col items-stretch gap-2"
          />
        }
      >
        <FieldsetLegend className="py-1">Index method</FieldsetLegend>
        {techniques.map((technique) => (
          <FieldItem key={technique.value}>
            <RadioItem<IndexingTechnique>
              value={technique.value}
              nativeButton
              render={<button type="button" />}
              aria-labelledby={`${id}-${technique.value}-title`}
              aria-describedby={`${id}-${technique.value}-description`}
              className="flex w-full items-start gap-3 rounded-xl border border-components-option-card-option-border bg-components-option-card-option-bg p-3 text-start outline-offset-2 outline-state-accent-solid transition-colors not-data-checked:hover:border-components-option-card-option-border-hover not-data-checked:hover:bg-components-option-card-option-bg-hover focus-visible:outline-2 focus-visible:outline-solid not-data-checked:active:bg-state-base-active data-checked:border-components-option-card-option-selected-border data-checked:bg-components-option-card-option-selected-bg motion-reduce:transition-none"
            >
              <span className="flex min-w-0 grow flex-col gap-0.5">
                <span
                  id={`${id}-${technique.value}-title`}
                  className="system-sm-semibold text-text-primary"
                >
                  {technique.title}
                </span>
                <span
                  id={`${id}-${technique.value}-description`}
                  className="system-xs-regular text-text-tertiary"
                >
                  {technique.description}
                </span>
              </span>
              <RadioControl className="mt-0.5" />
            </RadioItem>
          </FieldItem>
        ))}
      </Fieldset>
    </Field>
  )
}
