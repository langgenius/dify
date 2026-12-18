import type {
  AutocompleteActions,
  AutocompleteChangeEventDetails,
  AutocompleteChangeEventReason,
  AutocompleteHighlightEventDetails,
  AutocompleteOpenChangeEventDetails,
  AutocompleteProps,
} from '@langgenius/dify-ui/autocomplete'
import {
  Autocomplete,
  AutocompleteClear,
  AutocompleteCollection,
  AutocompleteGroup,
  AutocompleteInput,
  AutocompleteInputGroup,
  AutocompleteItem,
  AutocompleteList,
  AutocompleteTrigger,
  useAutocompleteFilteredItems,
} from '@langgenius/dify-ui/autocomplete'
import * as React from 'react'
import { expectTypeOf } from 'vite-plus/test'

type Suggestion = {
  value: string
  label: string
}

type SuggestionGroup = {
  label: string
  items: readonly Suggestion[]
}

const suggestions: readonly Suggestion[] = [
  { value: 'workflow', label: 'Workflow' },
  { value: 'dataset', label: 'Dataset' },
]

const suggestionGroups: readonly SuggestionGroup[] = [{ label: 'Resources', items: suggestions }]

export function autocompleteActionsTypeContract() {
  const actionsRef = React.createRef<AutocompleteActions>()
  expectTypeOf(actionsRef.current).toEqualTypeOf<
    NonNullable<AutocompleteProps<string>['actionsRef']>['current']
  >()
  return <Autocomplete actionsRef={actionsRef} />
}

export function autocompleteVariantTypeContracts(optionalSize?: 'sm' | 'md' | 'lg') {
  const validSizes = (
    <React.Fragment>
      <AutocompleteInputGroup size={undefined} />
      <AutocompleteInput size={optionalSize} />
      <AutocompleteTrigger size={undefined} />
      <AutocompleteClear size={optionalSize} />
    </React.Fragment>
  )
  // @ts-expect-error AutocompleteInputGroup size does not accept null.
  const inputGroup = <AutocompleteInputGroup size={null} />
  // @ts-expect-error AutocompleteInput size does not accept null.
  const input = <AutocompleteInput size={null} />
  // @ts-expect-error AutocompleteTrigger size does not accept null.
  const trigger = <AutocompleteTrigger size={null} />
  // @ts-expect-error AutocompleteClear size does not accept null.
  const clear = <AutocompleteClear size={null} />

  return { validSizes, inputGroup, input, trigger, clear }
}

function AutocompleteFilteredGroupsList() {
  const filteredGroups = useAutocompleteFilteredItems<SuggestionGroup>()
  expectTypeOf(filteredGroups).toEqualTypeOf<readonly SuggestionGroup[]>()

  return (
    <AutocompleteList<SuggestionGroup>>
      {(group) => (
        <AutocompleteGroup<Suggestion> key={group.label} items={group.items}>
          <AutocompleteCollection<Suggestion>>
            {(item, index) => {
              expectTypeOf(item).toEqualTypeOf<Suggestion>()
              expectTypeOf(index).toEqualTypeOf<number>()
              return <AutocompleteItem<Suggestion> value={item}>{item.label}</AutocompleteItem>
            }}
          </AutocompleteCollection>
        </AutocompleteGroup>
      )}
    </AutocompleteList>
  )
}

export function autocompleteGenericContracts() {
  expectTypeOf<ReturnType<typeof useAutocompleteFilteredItems<string>>>().toEqualTypeOf<
    readonly string[]
  >()

  const flat = (
    <Autocomplete
      items={suggestions}
      value="work"
      onValueChange={(value, details) => {
        expectTypeOf(value).toEqualTypeOf<string>()
        expectTypeOf(details).toEqualTypeOf<AutocompleteChangeEventDetails>()
        expectTypeOf(details.reason).toEqualTypeOf<AutocompleteChangeEventReason>()
        details.cancel()
      }}
      onOpenChange={(_open, details) => {
        expectTypeOf(details).toEqualTypeOf<AutocompleteOpenChangeEventDetails>()
        details.preventUnmountOnClose()
      }}
      itemToStringValue={(item) => {
        expectTypeOf(item).toEqualTypeOf<Suggestion>()
        return item.label
      }}
      filter={(item, query) => {
        expectTypeOf(item).toEqualTypeOf<Suggestion>()
        expectTypeOf(query).toEqualTypeOf<string>()
        return item.label.includes(query)
      }}
      onItemHighlighted={(highlighted, details) => {
        expectTypeOf(highlighted).toEqualTypeOf<Suggestion | undefined>()
        expectTypeOf(details).toEqualTypeOf<AutocompleteHighlightEventDetails>()
      }}
    >
      <AutocompleteList<Suggestion>>
        {(item, index) => {
          expectTypeOf(item).toEqualTypeOf<Suggestion>()
          expectTypeOf(index).toEqualTypeOf<number>()
          return <AutocompleteItem<Suggestion> value={item}>{item.label}</AutocompleteItem>
        }}
      </AutocompleteList>
    </Autocomplete>
  )

  const grouped = (
    <Autocomplete
      items={suggestionGroups}
      itemToStringValue={(item) => {
        expectTypeOf(item).toEqualTypeOf<Suggestion>()
        return item.label
      }}
      onItemHighlighted={(highlighted) => {
        expectTypeOf(highlighted).toEqualTypeOf<Suggestion | undefined>()
      }}
    >
      <AutocompleteFilteredGroupsList />
    </Autocomplete>
  )

  const mismatchedItemToString = (
    // @ts-expect-error itemToStringValue receives the inferred Suggestion item, not a raw string.
    <Autocomplete items={suggestions} itemToStringValue={(item: string) => item} />
  )
  const invalidOnValueChange = (
    // @ts-expect-error Autocomplete onValueChange emits the input string value.
    <Autocomplete items={suggestions} onValueChange={(_value: number) => {}} />
  )
  // @ts-expect-error Autocomplete is a free-form text input and does not support multiple selection.
  const unsupportedMultiple = <Autocomplete items={suggestions} multiple />
  // @ts-expect-error AutocompleteItem value must match its explicit Value type.
  const wrongItemValue = <AutocompleteItem<Suggestion> value="workflow">Workflow</AutocompleteItem>
  const nullishItems = (
    // @ts-expect-error Nullish entries are not allowed when Suggestion items are expected.
    <Autocomplete<Suggestion> items={[{ value: 'workflow', label: 'Workflow' }, null]} />
  )
  // @ts-expect-error AutocompleteInput only supports sm, md, and lg sizes.
  const unsupportedInputSize = <AutocompleteInput size="xl" />

  return {
    flat,
    grouped,
    mismatchedItemToString,
    invalidOnValueChange,
    unsupportedMultiple,
    wrongItemValue,
    nullishItems,
    unsupportedInputSize,
  }
}
