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
import * as React from 'react'

type Member = { value: string; label: string; email: string }

const members: Member[] = [
  { value: 'u-1', label: 'Avery Chen', email: 'avery@dify.ai' },
  { value: 'u-2', label: 'Jordan Lee', email: 'jordan@dify.ai' },
  { value: 'u-3', label: 'Riley Park', email: 'riley@dify.ai' },
  { value: 'u-4', label: 'Sam Rivera', email: 'sam@dify.ai' },
  { value: 'u-5', label: 'Taylor Kim', email: 'taylor@dify.ai' },
  { value: 'u-6', label: 'Morgan Wu', email: 'morgan@dify.ai' },
]

// Stands in for a server search: it answers after a short delay with the members matching the
// query by name or email.
function useMemberSearch(query: string) {
  const { contains } = useSelectFilter()
  const [state, setState] = React.useState({ query, results: members })

  React.useEffect(() => {
    const timeout = setTimeout(() => {
      setState({
        query,
        results: members.filter((member) => contains(`${member.label} ${member.email}`, query)),
      })
    }, 400)
    return () => clearTimeout(timeout)
  }, [contains, query])

  return { results: state.results, pending: state.query !== query }
}

export function SelectFilterExternalDemo() {
  const [query, setQuery] = React.useState('')
  const { results, pending } = useMemberSearch(query)

  return (
    <Field className="w-full max-w-64">
      <SelectFilterProvider filter={null} value={query} onValueChange={setQuery}>
        <Select items={members}>
          <SelectLabel>App owner</SelectLabel>
          <SelectTrigger>
            <SelectValue placeholder="Choose a member" />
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
                  <SelectInput aria-label="Search members" placeholder="e.g. avery@dify.ai" />
                  <SelectClear />
                </SelectInputGroup>
                <SelectEmpty>{pending ? 'Searching…' : 'No members match'}</SelectEmpty>
                <SelectList>
                  {results.map((member) => (
                    <SelectItem key={member.value} value={member.value}>
                      <SelectItemText>{member.label}</SelectItemText>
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
