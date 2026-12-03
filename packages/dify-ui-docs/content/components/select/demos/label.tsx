import {
  Select,
  SelectContent,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'

const timezones = [
  { label: 'UTC', value: 'utc' },
  { label: 'Pacific (PST)', value: 'pst' },
  { label: 'Japan (JST)', value: 'jst' },
]

export function SelectLabelDemo() {
  return (
    <Select items={timezones}>
      <div className="flex w-64 flex-col gap-1">
        <SelectLabel>Timezone</SelectLabel>
        <SelectTrigger>
          <SelectValue placeholder="Select a timezone" />
        </SelectTrigger>
      </div>
      <SelectContent>
        {timezones.map((timezone) => (
          <SelectItem key={timezone.value} value={timezone.value}>
            <SelectItemText>{timezone.label}</SelectItemText>
            <SelectItemIndicator />
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
