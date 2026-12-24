import { Field } from '@langgenius/dify-ui/field'
import {
  Select,
  SelectClear,
  SelectEmpty,
  SelectFilterProvider,
  SelectGroup,
  SelectGroupLabel,
  SelectIcon,
  SelectInput,
  SelectInputGroup,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectSeparator,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'

const regions = [
  {
    name: 'Americas',
    countries: [
      { label: 'Argentina', value: 'ar' },
      { label: 'Brazil', value: 'br' },
      { label: 'Canada', value: 'ca' },
      { label: 'Mexico', value: 'mx' },
      { label: 'United States', value: 'us' },
    ],
  },
  {
    name: 'Europe',
    countries: [
      { label: 'France', value: 'fr' },
      { label: 'Germany', value: 'de' },
      { label: 'Ireland', value: 'ie' },
      { label: 'Spain', value: 'es' },
    ],
  },
  {
    name: 'Asia Pacific',
    countries: [
      { label: 'Australia', value: 'au' },
      { label: 'Japan', value: 'jp' },
      { label: 'Singapore', value: 'sg' },
      { label: 'South Korea', value: 'kr' },
    ],
  },
]

const items = regions.flatMap((region) => region.countries)

export function SelectFilterDemo() {
  return (
    <Field className="w-full max-w-64">
      <SelectFilterProvider>
        <Select items={items} defaultValue="de">
          <SelectLabel>Country</SelectLabel>
          <SelectTrigger>
            <SelectValue />
            <SelectIcon />
          </SelectTrigger>
          <SelectPortal>
            <SelectPositioner>
              <SelectPopup>
                <SelectInputGroup>
                  <span
                    aria-hidden
                    className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
                  />
                  <SelectInput aria-label="Search countries" placeholder="e.g. Japan" />
                  <SelectClear />
                </SelectInputGroup>
                <SelectEmpty>No countries match</SelectEmpty>
                <SelectList>
                  {regions.map((region, index) => (
                    <SelectGroup key={region.name}>
                      {index > 0 && <SelectSeparator />}
                      <SelectGroupLabel>{region.name}</SelectGroupLabel>
                      {region.countries.map((country) => (
                        <SelectItem key={country.value} value={country.value}>
                          <SelectItemText>{country.label}</SelectItemText>
                          <SelectItemIndicator />
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  ))}
                </SelectList>
              </SelectPopup>
            </SelectPositioner>
          </SelectPortal>
        </Select>
      </SelectFilterProvider>
    </Field>
  )
}
