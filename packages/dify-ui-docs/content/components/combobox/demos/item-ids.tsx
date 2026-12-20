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
  createComboboxItems,
} from '@langgenius/dify-ui/combobox'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import * as React from 'react'

type Airport = {
  code: string
  name: string
  inService: boolean
}

const airports: Airport[] = [
  { code: 'AMS', name: 'Amsterdam Schiphol', inService: true },
  { code: 'TXL', name: 'Berlin Tegel', inService: false },
  { code: 'CPH', name: 'Copenhagen Kastrup', inService: true },
  { code: 'DXB', name: 'Dubai International', inService: true },
  { code: 'FRA', name: 'Frankfurt am Main', inService: true },
  { code: 'HKG', name: 'Hong Kong International', inService: true },
  { code: 'IST', name: 'Istanbul Airport', inService: true },
  { code: 'LIS', name: 'Lisbon Humberto Delgado', inService: true },
  { code: 'LHR', name: 'London Heathrow', inService: true },
  { code: 'MEX', name: 'Mexico City Benito Juárez', inService: true },
  { code: 'JFK', name: 'New York John F. Kennedy', inService: true },
  { code: 'ICN', name: 'Seoul Incheon', inService: true },
  { code: 'SIN', name: 'Singapore Changi', inService: true },
  { code: 'SYD', name: 'Sydney Kingsford Smith', inService: true },
  { code: 'HND', name: 'Tokyo Haneda', inService: true },
  { code: 'YVR', name: 'Vancouver International', inService: true },
]

const airportItems = createComboboxItems(airports, {
  getValue: (airport) => airport.code,
  getLabel: (airport) => airport.name,
})

export function ComboboxItemIdsDemo() {
  const [airportCode, setAirportCode] = React.useState<string | null>('LIS')

  return (
    <Field className="w-full max-w-72">
      <FieldLabel>Home airport</FieldLabel>
      <Combobox<string, false, Airport>
        items={airportItems}
        value={airportCode}
        onValueChange={setAirportCode}
      >
        <ComboboxInputGroup>
          <ComboboxInput placeholder="e.g. Tokyo Haneda" />
          <ComboboxClear aria-label="Clear home airport" />
          <ComboboxInputTrigger />
        </ComboboxInputGroup>
        <ComboboxPortal>
          <ComboboxPositioner>
            <ComboboxPopup>
              <ComboboxEmpty>No airport matches.</ComboboxEmpty>
              <ComboboxList<Airport>>
                {(airport) => (
                  <ComboboxItem<string>
                    key={airport.code}
                    value={airport.code}
                    disabled={!airport.inService}
                  >
                    <ComboboxItemText>
                      {airport.name}{' '}
                      <span className="ms-1 system-xs-regular text-text-tertiary">
                        {airport.inService ? airport.code : 'Closed'}
                      </span>
                    </ComboboxItemText>
                    <ComboboxItemIndicator />
                  </ComboboxItem>
                )}
              </ComboboxList>
            </ComboboxPopup>
          </ComboboxPositioner>
        </ComboboxPortal>
      </Combobox>
      <p aria-live="polite" className="system-xs-regular text-text-tertiary">
        Saved value:{' '}
        <code className="font-mono system-xs-medium text-text-secondary">
          {airportCode ?? 'null'}
        </code>
      </p>
    </Field>
  )
}
