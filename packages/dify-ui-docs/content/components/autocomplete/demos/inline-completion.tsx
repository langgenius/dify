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
} from '@langgenius/dify-ui/autocomplete'
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'

const instructions = [
  'Summarize this conversation',
  'Summarize this dataset with citations',
  'Summarize this workflow run for an operator',
  'Translate the reply into Japanese',
]

export function AutocompleteInlineCompletionDemo() {
  return (
    <Field name="instruction" className="w-96">
      <FieldLabel>Instruction</FieldLabel>
      <Autocomplete items={instructions} mode="both">
        <AutocompleteInputGroup>
          <AutocompleteInput placeholder="Describe the task…" />
          <AutocompleteClear />
        </AutocompleteInputGroup>
        <AutocompletePortal>
          <AutocompletePositioner>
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
      <FieldDescription>Start from a saved instruction or write your own.</FieldDescription>
    </Field>
  )
}
