'use client'

import type { ComboboxPortalProps, ComboboxPositionerProps } from '@langgenius/dify-ui/combobox'
import type { ReactNode } from 'react'
import {
  Combobox,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxItem,
  ComboboxItemIndicator,
  ComboboxItemText,
  ComboboxList,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
  createComboboxItems,
} from '@langgenius/dify-ui/combobox'
import { useMemo } from 'react'

export type FilterComboboxOption<Value extends string = string> = {
  value: Value
  label: string
}

type FilterComboboxProps<Value extends string> = {
  options: readonly FilterComboboxOption<Value>[]
  value: Value[]
  onValueChange: (value: Value[]) => void
  children: ReactNode
}

/**
 * Filters by several options at once, matching the typed query against each option's label.
 * Place a `ComboboxTrigger` and `FilterComboboxContent` inside it.
 */
export function FilterCombobox<Value extends string>({
  options,
  value,
  onValueChange,
  children,
}: FilterComboboxProps<Value>) {
  const items = useMemo(
    () =>
      createComboboxItems(options, {
        getValue: (option) => option.value,
        getLabel: (option) => option.label,
      }),
    [options],
  )

  return (
    <Combobox<Value, true, FilterComboboxOption<Value>>
      multiple
      items={items}
      value={value}
      onValueChange={(nextValue) => onValueChange(nextValue)}
    >
      {children}
    </Combobox>
  )
}

type FilterComboboxContentProps = Pick<
  ComboboxPositionerProps,
  'align' | 'alignOffset' | 'sideOffset'
> & {
  label: string
  searchLabel: string
  emptyText: string
  container?: ComboboxPortalProps['container']
}

export function FilterComboboxContent({
  label,
  searchLabel,
  emptyText,
  container,
  align,
  alignOffset,
  sideOffset,
}: FilterComboboxContentProps) {
  return (
    <ComboboxPortal container={container}>
      <ComboboxPositioner align={align} alignOffset={alignOffset} sideOffset={sideOffset}>
        <ComboboxPopup aria-label={label} className="min-w-[min(15rem,var(--available-width))]">
          <ComboboxInputGroup>
            <span
              aria-hidden="true"
              className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
            />
            <ComboboxInput aria-label={searchLabel} placeholder={searchLabel} />
          </ComboboxInputGroup>
          <ComboboxEmpty>{emptyText}</ComboboxEmpty>
          <ComboboxList<FilterComboboxOption> aria-label={label}>
            {(option) => (
              <ComboboxItem<string> key={option.value} value={option.value}>
                <ComboboxItemText>{option.label}</ComboboxItemText>
                <ComboboxItemIndicator />
              </ComboboxItem>
            )}
          </ComboboxList>
        </ComboboxPopup>
      </ComboboxPositioner>
    </ComboboxPortal>
  )
}
