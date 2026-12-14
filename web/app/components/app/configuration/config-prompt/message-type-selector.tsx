'use client'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { memo } from 'react'
import { PromptRole } from '@/models/debug'

type Props = {
  value: PromptRole
  onChange: (value: PromptRole) => void
}

const roleItems = [
  { label: PromptRole.system, value: PromptRole.system },
  { label: PromptRole.user, value: PromptRole.user },
  { label: PromptRole.assistant, value: PromptRole.assistant },
] as const

const MessageTypeSelector = ({ value, onChange }: Props) => {
  return (
    <Select<PromptRole>
      items={roleItems}
      value={value}
      onValueChange={(nextValue) => {
        if (nextValue != null) onChange(nextValue)
      }}
    >
      <SelectTrigger
        size="small"
        aria-label={value}
        className="relative -inset-s-2 h-7 w-auto gap-0.5 rounded-lg bg-transparent ps-1.5 text-indigo-800 hover:bg-indigo-50 focus-visible:bg-indigo-50 data-popup-open:bg-indigo-100"
      >
        <SelectValue<PromptRole> className="text-sm font-semibold uppercase" />
        <SelectIcon />
      </SelectTrigger>
      <SelectContent align="start" sideOffset={2}>
        {roleItems.map((item) => (
          <SelectItem<PromptRole>
            key={item.value}
            value={item.value}
            className="h-9 px-3 text-sm font-medium text-text-secondary uppercase"
          >
            <SelectItemText>{item.label}</SelectItemText>
            <SelectItemIndicator />
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
export default memo(MessageTypeSelector)
