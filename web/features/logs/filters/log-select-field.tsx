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

export function LogSelectField<T extends string>({
  label,
  value,
  items,
  onChange,
  disabled = false,
}: {
  label: string
  value: T
  items: { value: T; label: string; menuLabel?: string }[]
  onChange: (value: T) => void
  disabled?: boolean
}) {
  return (
    <Select<T>
      value={value}
      items={items}
      onValueChange={(nextValue) => nextValue && onChange(nextValue)}
      disabled={disabled}
    >
      <div className="flex flex-col gap-1">
        <SelectLabel>{label}</SelectLabel>
        <SelectTrigger>
          <SelectValue />
          <SelectIcon />
        </SelectTrigger>
      </div>
      <SelectContent>
        {items.map((option) => (
          <SelectItem key={option.value} value={option.value}>
            <SelectItemText>{option.menuLabel ?? option.label}</SelectItemText>
            <SelectItemIndicator />
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
