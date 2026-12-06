'use client'
import type { FC } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useClickAway } from 'ahooks'
import * as React from 'react'
import { useState } from 'react'

type Item = {
  value: string
  label: string
}
type Props = Readonly<{
  className?: string
  trigger?: React.JSX.Element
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
}>

const TypeSelector: FC<Props> = ({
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
}) => {
  const noValue = value === '' || value === undefined || value === null
  const item = allOptions
    ? allOptions.find((item) => item.value === value)
    : list.find((item) => item.value === value)
  const [showOption, setShowOption] = useState(false)
  const ref = React.useRef(null)
  useClickAway(() => {
    setShowOption(false)
  }, ref)
  return (
    <div
      className={cn(!trigger && !noLeft && '-inset-s-2', 'relative select-none', className)}
      ref={ref}
    >
      {trigger ? (
        <button
          type="button"
          disabled={readonly}
          onClick={() => setShowOption((isShown) => !isShown)}
          className="block w-full text-start focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
        >
          {trigger}
        </button>
      ) : (
        <button
          type="button"
          disabled={readonly}
          onClick={() => setShowOption((isShown) => !isShown)}
          className={cn(
            showOption && 'bg-state-base-hover',
            'flex h-5 w-full items-center rounded-md ps-1 pe-0.5 text-start text-xs font-semibold text-text-secondary hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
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
      )}

      {showOption && !readonly && (
        <div
          className={cn(
            'absolute top-6 z-10 w-30 rounded-lg border border-components-panel-border bg-components-panel-bg p-1 shadow-lg select-none',
            popupClassName,
          )}
        >
          {list.map((item) => (
            <button
              type="button"
              key={item.value}
              onClick={() => {
                setShowOption(false)
                onChange(item.value)
              }}
              className={cn(
                itemClassName,
                uppercase && 'uppercase',
                'flex h-7.5 w-full min-w-11 items-center justify-between rounded-lg px-3 text-start text-[13px] font-medium text-text-secondary hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
              )}
            >
              <div>{item.label}</div>
              {showChecked && item.value === value && (
                <span
                  aria-hidden
                  className="i-custom-vender-line-general-check size-4 text-text-primary"
                />
              )}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
export default React.memo(TypeSelector)
