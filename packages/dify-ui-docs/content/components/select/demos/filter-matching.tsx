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

const timezones = [
  { label: '(UTC-08:00) Pacific Time', value: 'America/Los_Angeles' },
  { label: '(UTC-05:00) Eastern Time', value: 'America/New_York' },
  { label: '(UTC+00:00) London', value: 'Europe/London' },
  { label: '(UTC+01:00) Berlin', value: 'Europe/Berlin' },
  { label: '(UTC+05:30) India', value: 'Asia/Kolkata' },
  { label: '(UTC+08:00) Shanghai', value: 'Asia/Shanghai' },
  { label: '(UTC+08:00) Singapore', value: 'Asia/Singapore' },
  { label: '(UTC+09:00) Tokyo', value: 'Asia/Tokyo' },
]

export function SelectFilterMatchingDemo() {
  return (
    <Field className="w-full max-w-72">
      <SelectFilterProvider>
        <Select items={timezones} defaultValue="Asia/Shanghai">
          <SelectLabel>Timezone</SelectLabel>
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
                  <SelectInput aria-label="Search timezones" placeholder="e.g. Asia/Tokyo" />
                  <SelectClear />
                </SelectInputGroup>
                <SelectEmpty>No timezones match</SelectEmpty>
                <SelectList>
                  {timezones.map((timezone) => (
                    <SelectItem
                      key={timezone.value}
                      value={timezone.value}
                      label={`${timezone.label} ${timezone.value}`}
                    >
                      <SelectItemText>{timezone.label}</SelectItemText>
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
