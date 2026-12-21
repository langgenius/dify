import {
  Combobox,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxItem,
  ComboboxItemIndicator,
  ComboboxItemText,
  ComboboxList,
} from '@langgenius/dify-ui/combobox'
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import * as React from 'react'

const gear = [
  'Down jacket',
  'First aid kit',
  'Fleece jacket',
  'Headlamp',
  'Hiking boots',
  'Hiking socks',
  'Passport',
  'Power bank',
  'Rain jacket',
  'Sleeping bag',
  'Sun hat',
  'Sunscreen',
  'Travel adapter',
  'Water bottle',
]

export function ComboboxInlineDemo() {
  const [packed, setPacked] = React.useState(['Passport', 'Headlamp'])

  return (
    <Field name="gear" className="w-full max-w-72">
      <FieldLabel>Gear</FieldLabel>
      <Combobox
        inline
        open
        multiple
        items={gear}
        value={packed}
        onValueChange={setPacked}
        onInputValueChange={(_query, details) => {
          if (details.isItemPress) details.cancel()
        }}
      >
        <ComboboxInputGroup>
          <ComboboxInput placeholder="e.g. jacket" />
        </ComboboxInputGroup>
        <ComboboxEmpty>No gear matches.</ComboboxEmpty>
        <ComboboxList<string> aria-label="Gear" className="overscroll-auto">
          {(item) => (
            <ComboboxItem key={item} value={item}>
              <ComboboxItemText>{item}</ComboboxItemText>
              <ComboboxItemIndicator />
            </ComboboxItem>
          )}
        </ComboboxList>
      </Combobox>
      <FieldDescription>
        {packed.length > 0 ? `Packed: ${packed.join(', ')}` : 'Nothing packed yet.'}
      </FieldDescription>
    </Field>
  )
}
