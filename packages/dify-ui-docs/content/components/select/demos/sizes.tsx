import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'

const logLevels = [
  { label: 'Debug', value: 'debug' },
  { label: 'Info', value: 'info' },
  { label: 'Warning', value: 'warning' },
  { label: 'Error', value: 'error' },
  { label: 'Fatal', value: 'fatal' },
  { label: 'Off', value: 'off' },
]

const sizes = [
  { size: 'small', label: 'Small', defaultValue: 'warning' },
  { size: 'medium', label: 'Medium', defaultValue: 'info' },
  { size: 'large', label: 'Large', defaultValue: 'debug' },
] as const

export function SelectSizesDemo() {
  return (
    <div className="flex w-full max-w-64 flex-col gap-4">
      {sizes.map((entry) => (
        <Select key={entry.size} items={logLevels} defaultValue={entry.defaultValue}>
          <div className="flex flex-col gap-1">
            <SelectLabel>{entry.label}</SelectLabel>
            <SelectTrigger size={entry.size}>
              <SelectValue />
              <SelectIcon />
            </SelectTrigger>
          </div>
          <SelectContent>
            {logLevels.map((level) => (
              <SelectItem key={level.value} value={level.value}>
                <SelectItemText>{level.label}</SelectItemText>
                <SelectItemIndicator />
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      ))}
    </div>
  )
}
