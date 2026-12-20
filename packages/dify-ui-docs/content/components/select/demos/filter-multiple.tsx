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
} from '@langgenius/dify-ui/select'

const tags = [
  { label: 'Customer support', value: 'support' },
  { label: 'Internal tools', value: 'internal' },
  { label: 'Marketing', value: 'marketing' },
  { label: 'Sales', value: 'sales' },
  { label: 'Research', value: 'research' },
  { label: 'Engineering', value: 'engineering' },
  { label: 'Finance', value: 'finance' },
  { label: 'Legal', value: 'legal' },
] as const

type Tag = (typeof tags)[number]['value']

const tagLabels = Object.fromEntries(tags.map((tag) => [tag.value, tag.label])) as {
  [Key in Tag]: string
}

function renderSelected(value: readonly Tag[] | null) {
  if (!value || value.length === 0) return 'All tags'
  const first = tagLabels[value[0]!]
  return value.length === 1 ? first : `${first} (+${value.length - 1} more)`
}

export function SelectFilterMultipleDemo() {
  return (
    <Field className="w-full max-w-64">
      <SelectFilterProvider>
        <Select<Tag, true> multiple items={tags}>
          <SelectLabel>Filter apps by tag</SelectLabel>
          <SelectTrigger>
            <SelectValue<Tag, true>>{renderSelected}</SelectValue>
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
                  <SelectInput aria-label="Search tags" placeholder="e.g. Sales" />
                  <SelectClear />
                </SelectInputGroup>
                <SelectEmpty>No tags match</SelectEmpty>
                <SelectList>
                  {tags.map((tag) => (
                    <SelectItem<Tag> key={tag.value} value={tag.value}>
                      <SelectItemText>{tag.label}</SelectItemText>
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
