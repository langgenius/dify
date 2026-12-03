import {
  Combobox,
  ComboboxClear,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxInputTrigger,
  ComboboxItem,
  ComboboxItemIndicator,
  ComboboxItemText,
  ComboboxList,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
} from '@langgenius/dify-ui/combobox'
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'

type KnowledgeBase = {
  value: string
  label: string
}

const knowledgeBases: KnowledgeBase[] = [
  { value: 'product-docs', label: 'Product documentation' },
  { value: 'support-tickets', label: 'Support tickets 2026' },
  { value: 'release-notes', label: 'Release notes' },
  { value: 'sales-playbook', label: 'Sales playbook' },
  { value: 'api-reference', label: 'API reference' },
  { value: 'onboarding', label: 'Employee onboarding' },
]

export function ComboboxHeroDemo() {
  return (
    <Field name="knowledgeBase" className="w-72">
      <FieldLabel>Knowledge base</FieldLabel>
      <Combobox items={knowledgeBases} defaultValue={knowledgeBases[0]}>
        <ComboboxInputGroup>
          <ComboboxInput placeholder="Search knowledge bases…" />
          <ComboboxClear />
          <ComboboxInputTrigger />
        </ComboboxInputGroup>
        <ComboboxPortal>
          <ComboboxPositioner>
            <ComboboxPopup>
              <ComboboxEmpty>No knowledge base matches.</ComboboxEmpty>
              <ComboboxList<KnowledgeBase>>
                {(knowledgeBase) => (
                  <ComboboxItem key={knowledgeBase.value} value={knowledgeBase}>
                    <ComboboxItemText>{knowledgeBase.label}</ComboboxItemText>
                    <ComboboxItemIndicator />
                  </ComboboxItem>
                )}
              </ComboboxList>
            </ComboboxPopup>
          </ComboboxPositioner>
        </ComboboxPortal>
      </Combobox>
      <FieldDescription>The chatbot answers from this knowledge base.</FieldDescription>
    </Field>
  )
}
