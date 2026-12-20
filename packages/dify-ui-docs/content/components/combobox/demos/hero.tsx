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
import { Field, FieldLabel } from '@langgenius/dify-ui/field'

type City = {
  value: string
  label: string
}

const cities: City[] = [
  { value: 'amsterdam', label: 'Amsterdam' },
  { value: 'barcelona', label: 'Barcelona' },
  { value: 'buenos-aires', label: 'Buenos Aires' },
  { value: 'cape-town', label: 'Cape Town' },
  { value: 'copenhagen', label: 'Copenhagen' },
  { value: 'istanbul', label: 'Istanbul' },
  { value: 'kyoto', label: 'Kyoto' },
  { value: 'lisbon', label: 'Lisbon' },
  { value: 'marrakesh', label: 'Marrakesh' },
  { value: 'mexico-city', label: 'Mexico City' },
  { value: 'reykjavik', label: 'Reykjavík' },
  { value: 'seoul', label: 'Seoul' },
  { value: 'singapore', label: 'Singapore' },
  { value: 'sydney', label: 'Sydney' },
  { value: 'vancouver', label: 'Vancouver' },
  { value: 'vienna', label: 'Vienna' },
]

export function ComboboxHeroDemo() {
  return (
    <Field name="destination" className="w-full max-w-72">
      <FieldLabel>Destination</FieldLabel>
      <Combobox items={cities}>
        <ComboboxInputGroup>
          <ComboboxInput placeholder="e.g. Lisbon" />
          <ComboboxClear />
          <ComboboxInputTrigger />
        </ComboboxInputGroup>
        <ComboboxPortal>
          <ComboboxPositioner>
            <ComboboxPopup>
              <ComboboxEmpty>No city matches.</ComboboxEmpty>
              <ComboboxList<City>>
                {(city) => (
                  <ComboboxItem key={city.value} value={city}>
                    <ComboboxItemText>{city.label}</ComboboxItemText>
                    <ComboboxItemIndicator />
                  </ComboboxItem>
                )}
              </ComboboxList>
            </ComboboxPopup>
          </ComboboxPositioner>
        </ComboboxPortal>
      </Combobox>
    </Field>
  )
}
