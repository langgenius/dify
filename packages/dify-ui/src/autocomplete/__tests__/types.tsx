import type { AutocompleteActions, AutocompleteProps } from '@langgenius/dify-ui/autocomplete'
import {
  Autocomplete,
  AutocompleteClear,
  AutocompleteInput,
  AutocompleteInputGroup,
  AutocompleteTrigger,
} from '@langgenius/dify-ui/autocomplete'
import * as React from 'react'
import { expectTypeOf } from 'vite-plus/test'

export function autocompleteActionsTypeContract() {
  const actionsRef = React.createRef<AutocompleteActions>()
  expectTypeOf(actionsRef.current).toEqualTypeOf<
    NonNullable<AutocompleteProps<string>['actionsRef']>['current']
  >()
  return <Autocomplete actionsRef={actionsRef} />
}

export function autocompleteVariantTypeContracts() {
  // @ts-expect-error AutocompleteInputGroup size does not accept null.
  const inputGroup = <AutocompleteInputGroup size={null} />
  // @ts-expect-error AutocompleteInput size does not accept null.
  const input = <AutocompleteInput size={null} />
  // @ts-expect-error AutocompleteTrigger size does not accept null.
  const trigger = <AutocompleteTrigger size={null} />
  // @ts-expect-error AutocompleteClear size does not accept null.
  const clear = <AutocompleteClear size={null} />

  return { inputGroup, input, trigger, clear }
}
