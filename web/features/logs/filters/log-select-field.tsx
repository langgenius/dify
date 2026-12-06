import { IconButton } from '@langgenius/dify-ui/icon-button'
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
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'

export function LogSelectField<T extends string>({
  label,
  value,
  clearedValue,
  items,
  onChange,
  disabled = false,
}: {
  label: string
  value: T
  clearedValue: T
  items: { value: T; label: string }[]
  onChange: (value: T) => void
  disabled?: boolean
}) {
  const { t } = useTranslation(['appLog'])
  const triggerRef = useRef<HTMLButtonElement>(null)
  const canClear = value !== clearedValue

  return (
    <Select<T>
      value={value}
      items={items}
      onValueChange={(nextValue) => nextValue && onChange(nextValue)}
      disabled={disabled}
    >
      <div className="flex flex-col gap-1.5">
        <SelectLabel>{label}</SelectLabel>
        <div className="relative">
          <SelectTrigger
            ref={triggerRef}
            showIcon={!canClear}
            className={canClear ? 'pe-8' : undefined}
          >
            <SelectValue />
          </SelectTrigger>
          {canClear && (
            <IconButton
              type="button"
              size="sm"
              variant="ghost"
              aria-label={t(($) => $['export.clearFilter'], { label })}
              className="absolute inset-e-1.5 top-1/2 -translate-y-1/2"
              disabled={disabled}
              onClick={() => {
                triggerRef.current?.focus()
                onChange(clearedValue)
              }}
            >
              <span className="i-ri-close-circle-fill size-3.5 text-text-quaternary" aria-hidden />
            </IconButton>
          )}
        </div>
      </div>
      <SelectContent>
        {items.map((option) => (
          <SelectItem key={option.value} value={option.value}>
            <SelectItemText>{option.label}</SelectItemText>
            <SelectItemIndicator />
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
