import {
  Autocomplete,
  AutocompleteClear,
  AutocompleteEmpty,
  AutocompleteInput,
  AutocompleteInputGroup,
  AutocompleteItem,
  AutocompleteItemText,
  AutocompleteList,
  AutocompletePopup,
  AutocompletePortal,
  AutocompletePositioner,
  AutocompleteTrigger,
} from '@langgenius/dify-ui/autocomplete'
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'

const tags = [
  'analytics',
  'code-review',
  'compliance',
  'customer-support',
  'data-extraction',
  'document-parser',
  'internal-ops',
  'knowledge-base',
  'onboarding',
  'production',
  'rag-qa',
  'sales-assistant',
  'staging',
  'summarization',
  'ticket-triage',
  'translation',
]

export function AutocompleteHeroDemo() {
  return (
    <Field name="appTag" className="w-full max-w-72">
      <FieldLabel>App tag</FieldLabel>
      <Autocomplete items={tags} openOnInputClick>
        <AutocompleteInputGroup>
          <AutocompleteInput placeholder="Search or create a tag…" />
          <AutocompleteClear />
          <AutocompleteTrigger className="data-popup-open:bg-components-input-bg-hover data-popup-open:text-text-secondary" />
        </AutocompleteInputGroup>
        <AutocompletePortal>
          <AutocompletePositioner>
            <AutocompletePopup>
              <AutocompleteEmpty>
                No matching tag. The typed text becomes a new tag.
              </AutocompleteEmpty>
              <AutocompleteList<string>>
                {(tag) => (
                  <AutocompleteItem key={tag} value={tag}>
                    <AutocompleteItemText>{tag}</AutocompleteItemText>
                  </AutocompleteItem>
                )}
              </AutocompleteList>
            </AutocompletePopup>
          </AutocompletePositioner>
        </AutocompletePortal>
      </Autocomplete>
      <FieldDescription>Tags group apps on the Studio page.</FieldDescription>
    </Field>
  )
}
