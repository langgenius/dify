import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Select,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useTranslation } from 'react-i18next'

type ItemValue = number | string

export type Item<T extends ItemValue = ItemValue> = {
  value: T
  name: string
  triggerName?: string
} & Record<string, unknown>

type Props<T extends ItemValue> = {
  id?: string
  disabled?: boolean
  label?: string
  placeholder?: string
  'aria-labelledby'?: string
  className?: string
  panelClassName?: string
  showLeftIcon?: boolean
  leftIcon?: ReactNode
  showItemIndicator?: boolean
  value: T
  emptyValue?: T
  items: Item<T>[]
  onSelect: (item: Item<T>) => void
  onClear?: () => void
}

function Chip<T extends ItemValue>({
  id,
  disabled = false,
  label,
  placeholder,
  'aria-labelledby': ariaLabelledBy,
  className,
  panelClassName,
  showLeftIcon = true,
  leftIcon,
  showItemIndicator = true,
  value,
  emptyValue,
  items,
  onSelect,
  onClear,
}: Props<T>) {
  const { t } = useTranslation(['common'])
  const selectedItem = items.find((item) => Object.is(item.value, value))
  const triggerContent = selectedItem?.triggerName || selectedItem?.name || ''
  const fieldLabel = label ?? placeholder
  const triggerLabel = [fieldLabel, triggerContent].filter(Boolean).join(' ')
  const hasValue = selectedItem !== undefined && value !== '' && !Object.is(value, emptyValue)
  const showClear = hasValue && onClear !== undefined
  const clearLabel = triggerLabel
    ? `${t(($) => $['operation.clear'], { ns: 'common' })} ${triggerLabel}`
    : t(($) => $['operation.clear'], { ns: 'common' })

  return (
    <Select<T>
      disabled={disabled}
      value={selectedItem?.value ?? null}
      itemToStringLabel={(itemValue: T) =>
        items.find((item) => Object.is(item.value, itemValue))?.name ?? ''
      }
      itemToStringValue={(itemValue) => String(itemValue)}
      onValueChange={(nextValue) => {
        if (nextValue === null) return
        const selected = items.find((item) => Object.is(item.value, nextValue))
        if (selected) onSelect(selected)
      }}
    >
      <div className="relative w-fit max-w-full">
        <SelectTrigger
          id={id}
          aria-labelledby={ariaLabelledBy}
          aria-label={
            ariaLabelledBy
              ? undefined
              : triggerLabel || t(($) => $['placeholder.select'], { ns: 'common' })
          }
          className={cn(
            'h-auto min-h-8 w-fit max-w-full gap-1 border-[0.5px] border-transparent px-2 py-1 data-popup-open:bg-state-base-hover-alt! data-popup-open:hover:bg-state-base-hover-alt',
            hasValue &&
              'border-components-button-secondary-border! bg-components-button-secondary-bg! shadow-xs hover:border-components-button-secondary-border-hover hover:bg-components-button-secondary-bg-hover! data-popup-open:border-components-button-secondary-border-hover! data-popup-open:bg-components-button-secondary-bg-hover! data-popup-open:hover:border-components-button-secondary-border-hover data-popup-open:hover:bg-components-button-secondary-bg-hover!',
            showClear && 'pe-6',
            className,
          )}
        >
          <span className="flex min-w-0 grow items-center gap-1 text-start">
            {showLeftIcon && (
              <span aria-hidden="true" className="p-0.5">
                {leftIcon || (
                  <span
                    aria-hidden
                    className={cn(
                      'i-ri-filter-3-line block size-4 text-text-tertiary',
                      hasValue && 'text-text-secondary',
                    )}
                  />
                )}
              </span>
            )}
            <span
              className={cn(
                'flex min-w-0 grow items-center gap-0.5 first-line:p-1',
                fieldLabel && 'gap-1 px-1',
              )}
            >
              {label && (
                <span className="shrink-0 system-sm-regular text-text-tertiary">{label}</span>
              )}
              <SelectValue
                className={cn(
                  'system-sm-regular text-text-tertiary',
                  hasValue && 'text-text-secondary',
                  fieldLabel && hasValue && 'system-sm-medium',
                )}
              >
                {!hasValue && placeholder ? placeholder : triggerContent}
              </SelectValue>
            </span>
          </span>
          {!showClear && <SelectIcon />}
        </SelectTrigger>
        {showClear && (
          <button
            type="button"
            disabled={disabled}
            aria-label={clearLabel}
            className="group/clear absolute inset-e-1.5 top-1/2 flex size-5 -translate-y-1/2 touch-manipulation items-center justify-center rounded-md border-none bg-transparent p-0 outline-hidden focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid disabled:cursor-not-allowed disabled:opacity-50"
            onClick={onClear}
          >
            <span
              aria-hidden
              className="i-ri-close-circle-fill block size-3.5 text-text-quaternary group-hover/clear:text-text-tertiary"
            />
          </button>
        )}
        <SelectPortal>
          <SelectPositioner>
            <SelectPopup
              className={cn(
                'relative w-60 rounded-xl border-[0.5px] bg-components-panel-bg-blur p-0 text-sm text-text-secondary shadow-lg outline-hidden backdrop-blur-[5px] focus:outline-hidden focus-visible:outline-hidden',
                panelClassName,
              )}
            >
              <SelectList className="max-h-72 p-1">
                {items.map((item) => (
                  <SelectItem<T> key={item.value} value={item.value}>
                    <SelectItemText title={item.name}>{item.name}</SelectItemText>
                    {showItemIndicator && <SelectItemIndicator />}
                  </SelectItem>
                ))}
              </SelectList>
            </SelectPopup>
          </SelectPositioner>
        </SelectPortal>
      </div>
    </Select>
  )
}

export default Chip
