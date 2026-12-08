'use client'
import type { JSX } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
} from '@langgenius/dify-ui/select'
import { memo } from 'react'

type Item<T extends string | number = string> = {
  value: T
  label: string
}
type Props<T extends string | number = string> = {
  'aria-label'?: string
  className?: string
  trigger?: JSX.Element
  dropdownIconClassName?: string
  noLeft?: boolean
  options: Item<T>[]
  allOptions?: Item<T>[]
  value?: T | null
  placeholder?: string
  onChange: (value: T) => void
  uppercase?: boolean
  popupClassName?: string
  triggerClassName?: string
  itemClassName?: string
  readonly?: boolean
  showChecked?: boolean
}

const TypeSelector = <T extends string | number = string>({
  'aria-label': ariaLabel,
  className,
  trigger,
  dropdownIconClassName = 'i-custom-vender-line-arrows-chevron-selector-vertical',
  noLeft,
  options: list,
  allOptions,
  value,
  placeholder = '',
  onChange,
  uppercase,
  triggerClassName,
  popupClassName,
  itemClassName,
  readonly,
  showChecked,
}: Props<T>) => {
  const noValue = value === '' || value === undefined || value === null
  const items = allOptions ?? list
  const item = items.find((option) => option.value === value)
  const triggerAriaLabel = ariaLabel ?? ((!noValue ? item?.label : placeholder) || undefined)

  return (
    <Select<T>
      items={items}
      value={noValue ? null : value}
      disabled={readonly}
      onValueChange={(nextValue) => {
        if (nextValue != null) onChange(nextValue)
      }}
    >
      {trigger ? (
        <SelectTrigger
          aria-label={triggerAriaLabel}
          className={cn(
            'relative h-auto w-auto bg-transparent p-0 text-start select-none *:last:hidden hover:bg-transparent focus-visible:bg-transparent data-disabled:cursor-default data-disabled:bg-transparent data-disabled:hover:bg-transparent data-popup-open:bg-transparent',
            className,
          )}
        >
          {trigger}
        </SelectTrigger>
      ) : (
        <SelectTrigger
          aria-label={triggerAriaLabel}
          className={cn(
            !noLeft && '-inset-s-2',
            'relative h-5 w-auto gap-0 rounded-md bg-transparent py-0 ps-1 pe-0.5 text-start text-xs font-semibold text-text-secondary select-none *:last:hidden hover:bg-state-base-hover focus-visible:bg-state-base-hover data-disabled:cursor-default data-disabled:bg-transparent data-disabled:text-text-secondary data-disabled:hover:bg-transparent data-popup-open:bg-state-base-hover',
            className,
          )}
        >
          <span className="inline-flex items-center">
            <span
              className={cn(
                'text-sm font-semibold',
                uppercase && 'uppercase',
                noValue && 'text-text-tertiary',
                triggerClassName,
              )}
            >
              {!noValue ? item?.label : placeholder}
            </span>
            {!readonly && <span aria-hidden className={cn(dropdownIconClassName, 'size-3')} />}
          </span>
        </SelectTrigger>
      )}

      <SelectContent align="start" sideOffset={4} className={cn('select-none', popupClassName)}>
        {list.map((option) => (
          <SelectItem<T>
            key={option.value}
            value={option.value}
            className={cn(
              'h-7.5 min-w-11 justify-between px-3 text-[13px] font-medium text-text-secondary',
              itemClassName,
              uppercase && 'uppercase',
            )}
          >
            <SelectItemText>{option.label}</SelectItemText>
            {showChecked && <SelectItemIndicator className="text-text-primary" />}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
export default memo(TypeSelector) as typeof TypeSelector
