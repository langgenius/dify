import {
  Autocomplete,
  AutocompleteClear,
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

const instructions = [
  'Summarize this conversation',
  'Summarize this dataset with citations',
  'Summarize this workflow run for an operator',
  'Translate the reply into Japanese',
  'Translate the reply into Spanish',
  'Translate the product changelog into Chinese',
  'Extract invoice line items as JSON',
  'Extract action items and owners from notes',
  'Extract key entities from support tickets',
  'Rewrite this response in a concise tone',
  'Rewrite the error message for end users',
  'Classify incoming tickets by urgency',
  'Classify customer feedback by sentiment',
  'Draft a follow-up email from the transcript',
]

export function AutocompleteInlineCompletionDemo() {
  return (
    <Field name="instruction" className="w-full max-w-96">
      <FieldLabel>Instruction</FieldLabel>
      <Autocomplete items={instructions} mode="both">
        <AutocompleteInputGroup>
          <AutocompleteInput placeholder="Try “Summarize” or “Extract”…" />
          <AutocompleteClear />
          <AutocompleteTrigger className="data-popup-open:bg-components-input-bg-hover data-popup-open:text-text-secondary" />
        </AutocompleteInputGroup>
        <AutocompletePortal>
          <AutocompletePositioner className="data-empty:hidden">
            <AutocompletePopup>
              <AutocompleteList<string>>
                {(instruction) => (
                  <AutocompleteItem key={instruction} value={instruction}>
                    <AutocompleteItemText>{instruction}</AutocompleteItemText>
                  </AutocompleteItem>
                )}
              </AutocompleteList>
            </AutocompletePopup>
          </AutocompletePositioner>
        </AutocompletePortal>
      </Autocomplete>
      <FieldDescription>
        Type a prefix to preview an inline completion, or keep any custom instruction.
      </FieldDescription>
    </Field>
  )
}
