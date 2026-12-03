import {
  Autocomplete,
  AutocompleteClear,
  AutocompleteCollection,
  AutocompleteEmpty,
  AutocompleteGroup,
  AutocompleteGroupLabel,
  AutocompleteInput,
  AutocompleteInputGroup,
  AutocompleteItem,
  AutocompleteItemText,
  AutocompleteList,
  AutocompletePopup,
  AutocompletePortal,
  AutocompletePositioner,
  AutocompleteSeparator,
  useAutocompleteFilteredItems,
} from '@langgenius/dify-ui/autocomplete'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'

type Variable = {
  value: string
  label: string
  type: string
}

type VariableGroup = {
  label: string
  items: Variable[]
}

const variableGroups: VariableGroup[] = [
  {
    label: 'Start',
    items: [
      { value: 'sys.query', label: 'sys.query', type: 'String' },
      { value: 'sys.files', label: 'sys.files', type: 'Array[File]' },
      { value: 'sys.user_id', label: 'sys.user_id', type: 'String' },
    ],
  },
  {
    label: 'Knowledge Retrieval',
    items: [{ value: 'retrieval.result', label: 'retrieval.result', type: 'Array[Object]' }],
  },
  {
    label: 'LLM',
    items: [
      { value: 'llm.text', label: 'llm.text', type: 'String' },
      { value: 'llm.usage', label: 'llm.usage', type: 'Object' },
    ],
  },
]

function VariableList() {
  const groups = useAutocompleteFilteredItems<VariableGroup>()

  return (
    <AutocompleteList>
      {groups.map((group, index) => (
        <AutocompleteGroup key={group.label} items={group.items}>
          {index > 0 && <AutocompleteSeparator />}
          <AutocompleteGroupLabel>{group.label}</AutocompleteGroupLabel>
          <AutocompleteCollection<Variable>>
            {(variable) => (
              <AutocompleteItem key={variable.value} value={variable}>
                <AutocompleteItemText>{variable.label}</AutocompleteItemText>
                <span className="shrink-0 system-xs-regular text-text-tertiary">
                  {variable.type}
                </span>
              </AutocompleteItem>
            )}
          </AutocompleteCollection>
        </AutocompleteGroup>
      ))}
    </AutocompleteList>
  )
}

export function AutocompleteGroupsDemo() {
  return (
    <Field name="outputVariable" className="w-80">
      <FieldLabel>Output variable</FieldLabel>
      <Autocomplete items={variableGroups} openOnInputClick>
        <AutocompleteInputGroup>
          <AutocompleteInput placeholder="Type or pick a variable…" />
          <AutocompleteClear />
        </AutocompleteInputGroup>
        <AutocompletePortal>
          <AutocompletePositioner>
            <AutocompletePopup>
              <AutocompleteEmpty>No upstream variable matches.</AutocompleteEmpty>
              <VariableList />
            </AutocompletePopup>
          </AutocompletePositioner>
        </AutocompletePortal>
      </Autocomplete>
    </Field>
  )
}
