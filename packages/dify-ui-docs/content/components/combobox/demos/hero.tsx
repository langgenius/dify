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
  { value: 'api-reference', label: 'API reference' },
  { value: 'release-notes', label: 'Release notes' },
  { value: 'support-tickets', label: 'Support tickets 2026' },
  { value: 'refund-policy', label: 'Refund & billing policy' },
  { value: 'security-faq', label: 'Security & compliance FAQ' },
  { value: 'enterprise-sla', label: 'Enterprise SLA terms' },
  { value: 'sales-playbook', label: 'Sales playbook' },
  { value: 'onboarding-guide', label: 'Customer onboarding guide' },
  { value: 'sdk-migration', label: 'SDK migration guides' },
  { value: 'runbooks', label: 'Troubleshooting runbooks' },
  { value: 'model-benchmarks', label: 'Model provider benchmarks' },
  { value: 'prompt-handbook', label: 'Prompt engineering handbook' },
  { value: 'webhook-schemas', label: 'Webhook payload schemas' },
  { value: 'workspace-admin', label: 'Workspace admin guide' },
  { value: 'privacy-gdpr', label: 'Privacy & GDPR handbook' },
]

export function ComboboxHeroDemo() {
  return (
    <Field name="knowledgeBase" className="w-full max-w-72">
      <FieldLabel>Knowledge base</FieldLabel>
      <Combobox items={knowledgeBases}>
        <ComboboxInputGroup>
          <ComboboxInput placeholder="e.g. Product documentation" />
          <ComboboxClear />
          <ComboboxInputTrigger className="data-popup-open:bg-components-input-bg-hover data-popup-open:text-text-secondary" />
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
