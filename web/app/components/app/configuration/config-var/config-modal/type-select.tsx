'use client'
import type { InputVarType } from '@/app/components/workflow/types'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Select,
  SelectIcon,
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
import InputVarTypeIcon from '@/app/components/workflow/nodes/_base/components/input-var-type-icon'
import { inputVarTypeToVarType } from '@/app/components/workflow/nodes/_base/components/variable/utils'

export type Item = {
  value: InputVarType
  name: string
}

type Props = {
  label: string
  labelClassName?: string
  value: string | number
  onSelect: (value: Item) => void
  items: Item[]
  popupClassName?: string
  popupInnerClassName?: string
  readonly?: boolean
  hideChecked?: boolean
}
const TypeSelector = ({
  value,
  onSelect,
  items,
  popupInnerClassName,
  readonly,
  label,
  labelClassName = 'system-sm-semibold leading-8!',
}: Props) => {
  const selectedItem = value ? items.find((item) => item.value === value) : undefined

  return (
    <Select
      value={selectedItem?.value}
      readOnly={readonly}
      onValueChange={(nextValue) => {
        const selected = items.find((item) => item.value === nextValue)
        if (selected) onSelect(selected)
      }}
    >
      <SelectLabel className={cn('block w-full py-0 text-text-secondary', labelClassName)}>
        {label}
      </SelectLabel>
      <SelectTrigger
        className={cn('h-9 px-2 text-sm', readonly && 'cursor-not-allowed')}
        title={selectedItem?.name}
      >
        <SelectValue className="flex items-center justify-between">
          <span className="flex min-w-0 items-center">
            <InputVarTypeIcon
              type={selectedItem?.value as InputVarType}
              className="size-4 shrink-0 text-text-secondary"
            />
            <span
              className={cn(
                'ms-1.5 truncate text-components-input-text-filled',
                !selectedItem?.name && 'text-components-input-text-placeholder',
              )}
            >
              {selectedItem?.name}
            </span>
          </span>
          <span className="ms-2 flex shrink-0 items-center space-x-1">
            <Badge size="md">{inputVarTypeToVarType(selectedItem?.value as InputVarType)}</Badge>
          </span>
        </SelectValue>
        <SelectIcon />
      </SelectTrigger>
      <SelectPortal>
        <SelectPositioner>
          <SelectPopup
            className={cn(
              'w-(--anchor-width) rounded-md px-1 py-1 text-base sm:text-sm',
              popupInnerClassName,
            )}
          >
            <SelectList className="max-h-80 p-0">
              {items.map((item: Item) => (
                <SelectItem
                  key={item.value}
                  value={item.value}
                  className="h-9 justify-between px-2 text-text-secondary"
                  title={item.name}
                >
                  <SelectItemText className="flex items-center space-x-2">
                    <InputVarTypeIcon
                      type={item.value}
                      className="size-4 shrink-0 text-text-secondary"
                    />
                    <span title={item.name}>{item.name}</span>
                  </SelectItemText>
                  <Badge size="md">{inputVarTypeToVarType(item.value)}</Badge>
                  <SelectItemIndicator />
                </SelectItem>
              ))}
            </SelectList>
          </SelectPopup>
        </SelectPositioner>
      </SelectPortal>
    </Select>
  )
}

export default TypeSelector
