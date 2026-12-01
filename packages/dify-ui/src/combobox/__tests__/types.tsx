import type { ComboboxActions, ComboboxProps } from '@langgenius/dify-ui/combobox'
import {
  Combobox,
  ComboboxClear,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxInputTrigger,
} from '@langgenius/dify-ui/combobox'
import * as React from 'react'
import { expectTypeOf } from 'vite-plus/test'

export function comboboxActionsTypeContract() {
  const actionsRef = React.createRef<ComboboxActions>()
  expectTypeOf(actionsRef.current).toEqualTypeOf<
    NonNullable<ComboboxProps<string>['actionsRef']>['current']
  >()
  return <Combobox actionsRef={actionsRef} />
}

export function comboboxVariantTypeContracts() {
  // @ts-expect-error ComboboxInputGroup size does not accept null.
  const inputGroup = <ComboboxInputGroup size={null} />
  // @ts-expect-error ComboboxInput size does not accept null.
  const input = <ComboboxInput size={null} />
  // @ts-expect-error ComboboxClear size does not accept null.
  const clear = <ComboboxClear size={null} />
  // @ts-expect-error ComboboxInputTrigger size does not accept null.
  const trigger = <ComboboxInputTrigger size={null} />

  return { inputGroup, input, clear, trigger }
}
