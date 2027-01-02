import { Field } from '@langgenius/dify-ui/field'
import {
  Select,
  SelectClear,
  SelectEmpty,
  SelectFilterProvider,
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
  SelectTrigger,
  SelectValue,
  useSelectFilter,
} from '@langgenius/dify-ui/select'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import * as React from 'react'

type City = { value: string; label: string; country: string }

const cities: City[] = [
  { value: 'lisbon', label: 'Lisbon', country: 'Portugal' },
  { value: 'madrid', label: 'Madrid', country: 'Spain' },
  { value: 'montreal', label: 'Montreal', country: 'Canada' },
  { value: 'nairobi', label: 'Nairobi', country: 'Kenya' },
  { value: 'osaka', label: 'Osaka', country: 'Japan' },
  { value: 'oslo', label: 'Oslo', country: 'Norway' },
  { value: 'seoul', label: 'Seoul', country: 'South Korea' },
  { value: 'sydney', label: 'Sydney', country: 'Australia' },
]

// Stands in for a server search that answers after a short delay.
function useCitySearch(query: string) {
  const { contains } = useSelectFilter()
  const timeout = useTimeout()
  const [state, setState] = React.useState({ query, results: cities })

  React.useEffect(() => {
    timeout.start(400, () => {
      setState({
        query,
        results: cities.filter((city) => contains(`${city.label} ${city.country}`, query)),
      })
    })
    return timeout.clear
  }, [contains, query, timeout])

  return { results: state.results, pending: state.query !== query }
}

export function SelectFilterExternalDemo() {
  const [query, setQuery] = React.useState('')
  const { results, pending } = useCitySearch(query)

  return (
    <Field className="w-full max-w-64">
      <SelectFilterProvider filter={null} value={query} onValueChange={setQuery}>
        <Select items={cities}>
          <SelectLabel>City</SelectLabel>
          <SelectTrigger>
            <SelectValue placeholder="Choose a city" />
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
                  <SelectInput aria-label="Search cities" placeholder="e.g. Norway" />
                  <SelectClear />
                </SelectInputGroup>
                <SelectEmpty>{pending ? 'Searching…' : 'No cities match'}</SelectEmpty>
                <SelectList>
                  {results.map((city) => (
                    <SelectItem key={city.value} value={city.value}>
                      <SelectItemText>{city.label}</SelectItemText>
                      <SelectItemIndicator />
                    </SelectItem>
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
