'use client'

import type { CheckboxGroupProps } from '@langgenius/dify-ui/checkbox-group'
import type { PopoverContentProps, PopoverPortalProps } from '@langgenius/dify-ui/popover'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { CheckboxGroup } from '@langgenius/dify-ui/checkbox-group'
import { cn } from '@langgenius/dify-ui/cn'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'
import { PopoverPopup, PopoverPortal, PopoverPositioner } from '@langgenius/dify-ui/popover'
import { useState } from 'react'

type TagFilterPopoverSessionProps = Required<
  Pick<CheckboxGroupProps, 'value' | 'onValueChange'>
> & {
  options: { name: string; label: string }[]
  label: string
  searchLabel: string
  emptyText?: string
}

type TagFilterPopoverContentProps = Omit<PopoverContentProps, 'children' | 'aria-label'> &
  TagFilterPopoverSessionProps & {
    container?: PopoverPortalProps['container']
  }

function TagFilterPopoverSession({
  options,
  value,
  onValueChange,
  label,
  searchLabel,
  emptyText,
}: TagFilterPopoverSessionProps) {
  const [searchText, setSearchText] = useState('')
  const filteredOptions = options.filter((option) =>
    option.label.toLocaleLowerCase().includes(searchText.toLocaleLowerCase()),
  )

  return (
    <>
      <div className="p-2 pb-1">
        <InputGroup>
          <InputGroupInput
            type="search"
            name="tag-query"
            autoComplete="off"
            enterKeyHint="search"
            aria-label={searchLabel}
            className="[&::-webkit-search-cancel-button]:appearance-none [&::-webkit-search-decoration]:appearance-none"
            value={searchText}
            onValueChange={setSearchText}
            placeholder={searchLabel}
          />
          <InputGroupAddon className="ps-1.75 pe-0.75">
            <span
              aria-hidden
              className="i-ri-search-line size-4 text-components-input-text-placeholder"
            />
          </InputGroupAddon>
        </InputGroup>
      </div>
      <CheckboxGroup
        aria-label={label}
        value={value}
        onValueChange={onValueChange}
        className="max-h-112 min-h-0 overflow-y-auto overscroll-contain p-1"
      >
        {filteredOptions.map((option) => (
          <label
            key={option.name}
            className="flex min-h-7 cursor-pointer items-center rounded-lg px-2 py-1.5 select-none hover:bg-state-base-hover"
          >
            <Checkbox className="me-1" value={option.name} />
            <span className="min-w-0 px-1 system-sm-medium wrap-anywhere text-text-secondary">
              {option.label}
            </span>
          </label>
        ))}
      </CheckboxGroup>

      {emptyText && !filteredOptions.length && (
        <div className="p-3 text-center system-xs-regular text-text-tertiary">{emptyText}</div>
      )}
    </>
  )
}

export function TagFilterPopoverContent({
  options,
  value,
  onValueChange,
  label,
  searchLabel,
  emptyText,
  container,
  side,
  align,
  sideOffset,
  alignOffset,
  className,
  ...props
}: TagFilterPopoverContentProps) {
  return (
    <PopoverPortal container={container}>
      <PopoverPositioner
        side={side}
        align={align}
        sideOffset={sideOffset}
        alignOffset={alignOffset}
      >
        <PopoverPopup
          aria-label={label}
          className={(state) =>
            cn(
              'flex max-h-(--available-height) w-60 max-w-(--available-width) flex-col rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur shadow-lg backdrop-blur-xs',
              typeof className === 'function' ? className(state) : className,
            )
          }
          {...props}
        >
          <TagFilterPopoverSession
            options={options}
            value={value}
            onValueChange={onValueChange}
            label={label}
            searchLabel={searchLabel}
            emptyText={emptyText}
          />
        </PopoverPopup>
      </PopoverPositioner>
    </PopoverPortal>
  )
}
