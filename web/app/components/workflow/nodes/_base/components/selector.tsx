'use client'
import type { JSX } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Menu,
  MenuContent,
  MenuRadioGroup,
  MenuRadioItem,
  MenuRadioItemIndicator,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import { memo } from 'react'

type Item = {
  value: string
  label: string
}
type Props = {
  className?: string
  trigger?: JSX.Element
  dropdownIconClassName?: string
  noLeft?: boolean
  options: Item[]
  allOptions?: Item[]
  value: string
  placeholder?: string
  onChange: (value: any) => void
  uppercase?: boolean
  popupClassName?: string
  triggerClassName?: string
  itemClassName?: string
  readonly?: boolean
  showChecked?: boolean
}

const TypeSelector = ({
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
}: Props) => {
  const noValue = value === '' || value === undefined || value === null
  const item = allOptions
    ? allOptions.find((item) => item.value === value)
    : list.find((item) => item.value === value)

  return (
    <Menu disabled={readonly}>
      <MenuTrigger
        disabled={readonly}
        render={
          trigger ? (
            <button
              type="button"
              disabled={readonly}
              className={cn('relative block text-start select-none', className)}
            >
              {trigger}
            </button>
          ) : (
            <button
              type="button"
              disabled={readonly}
              className={cn(
                !noLeft && '-inset-s-2',
                'relative flex h-5 items-center rounded-md ps-1 pe-0.5 text-start text-xs font-semibold text-text-secondary select-none hover:bg-state-base-hover data-popup-open:bg-state-base-hover',
                className,
              )}
            >
              <div
                className={cn(
                  'text-sm font-semibold',
                  uppercase && 'uppercase',
                  noValue && 'text-text-tertiary',
                  triggerClassName,
                )}
              >
                {!noValue ? item?.label : placeholder}
              </div>
              {!readonly && <span aria-hidden className={cn(dropdownIconClassName, 'size-3')} />}
            </button>
          )
        }
      />

      <MenuContent
        align="start"
        sideOffset={4}
        className={cn('w-30 min-w-0 select-none', popupClassName)}
      >
        <MenuRadioGroup
          value={value}
          onValueChange={(nextValue) => {
            onChange(nextValue)
          }}
        >
          {list.map((option) => (
            <MenuRadioItem
              key={option.value}
              value={option.value}
              closeOnClick
              className={cn(
                'h-7.5 min-w-11 justify-between px-3 text-[13px] font-medium text-text-secondary',
                itemClassName,
                uppercase && 'uppercase',
              )}
            >
              <div>{option.label}</div>
              {showChecked && <MenuRadioItemIndicator className="text-text-primary" />}
            </MenuRadioItem>
          ))}
        </MenuRadioGroup>
      </MenuContent>
    </Menu>
  )
}
export default memo(TypeSelector)
