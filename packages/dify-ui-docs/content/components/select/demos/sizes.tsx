import { Field } from '@langgenius/dify-ui/field'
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
  { size: 'sm', label: 'Small', defaultValue: 'warning' },
  { size: 'md', label: 'Medium', defaultValue: 'info' },
  { size: 'lg', label: 'Large', defaultValue: 'debug' },
] as const

export function SelectSizesDemo() {
  return (
    <div className="flex w-full max-w-64 flex-col gap-4">
      {sizes.map((entry) => (
        <Field key={entry.size}>
          <Select items={logLevels} defaultValue={entry.defaultValue}>
            <SelectLabel>{entry.label}</SelectLabel>
            <SelectTrigger size={entry.size}>
              <SelectValue />
              <SelectIcon />
            </SelectTrigger>
            <SelectContent>
              {logLevels.map((level) => (
                <SelectItem key={level.value} value={level.value}>
                  <SelectItemText>{level.label}</SelectItemText>
                  <SelectItemIndicator />
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
      ))}
    </div>
  )
}
