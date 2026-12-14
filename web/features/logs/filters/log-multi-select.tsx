import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import {
  ComboboxChip,
  ComboboxChipRemove,
  ComboboxChips,
  ComboboxClear,
  ComboboxIcon,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxItemIndicator,
  ComboboxLabel,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
  ComboboxTrigger,
  ComboboxValue,
} from '@langgenius/dify-ui/combobox'
import { useDirection } from '@langgenius/dify-ui/direction-provider'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'

export function LogMultiSelectContent<Value>({
  variant,
  label,
  placeholder,
  icon,
  searchLabel,
  searchPlaceholder,
  value,
  getKey,
  getLabel,
  disabled,
  children,
}: {
  variant: 'toolbar' | 'field'
  label: string
  placeholder: string
  icon: string
  searchLabel: string
  searchPlaceholder: string
  value: Value[]
  getKey: (item: Value) => string
  getLabel: (item: Value) => string | undefined
  disabled?: boolean
  children: ReactNode
}) {
  const { t } = useTranslation(['appLog', 'common'])
  const direction = useDirection()
  const anchorRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const isField = variant === 'field'
  const hasSelection = value.length > 0
  const singleLabel = value.length === 1 ? getLabel(value[0]!) : undefined
  const selectedCountLabel = t(($) => $['dynamicSelect.selected'], {
    ns: 'common',
    count: value.length,
  })
  const summary = hasSelection ? (singleLabel ?? selectedCountLabel) : placeholder
  const triggerLabel = hasSelection ? [label, summary].join(' ') : label

  const searchBox = (
    <ComboboxInputGroup className="in-data-dify-combobox-popup:mx-3 in-data-dify-combobox-popup:mt-3">
      <span className="i-ri-search-line size-4 shrink-0 text-text-tertiary" aria-hidden />
      <ComboboxInput
        aria-label={searchLabel}
        aria-description={
          hasSelection
            ? t(
                ($) => $[direction === 'rtl' ? 'export.selectionHintRtl' : 'export.selectionHint'],
                {
                  ns: 'appLog',
                  selected: selectedCountLabel,
                },
              )
            : undefined
        }
        placeholder={searchPlaceholder}
        enterKeyHint="search"
      />
    </ComboboxInputGroup>
  )

  return (
    <>
      <div
        className={cn(
          isField ? 'flex flex-col gap-1' : 'w-fit max-w-full min-w-0',
          !isField && hasSelection && 'max-w-58',
        )}
      >
        {isField && <ComboboxLabel>{label}</ComboboxLabel>}
        <div
          ref={anchorRef}
          className={cn(
            'flex h-8 w-full min-w-0 items-center gap-1 rounded-lg',
            isField || !hasSelection
              ? 'bg-components-input-bg-normal hover:bg-state-base-hover-alt has-data-popup-open:bg-state-base-hover-alt'
              : 'border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg text-text-secondary shadow-xs hover:border-components-button-secondary-border-hover hover:bg-components-button-secondary-bg-hover has-data-popup-open:border-components-button-secondary-border-hover has-data-popup-open:bg-components-button-secondary-bg-hover',
            isField && 'text-components-input-text-filled',
            !isField && !hasSelection && 'text-text-tertiary',
            hasSelection && 'pe-1.5',
            disabled &&
              'cursor-not-allowed bg-components-input-bg-disabled text-components-input-text-disabled hover:bg-components-input-bg-disabled',
          )}
        >
          <ComboboxTrigger
            ref={triggerRef}
            aria-label={isField ? undefined : triggerLabel}
            className={cn(
              'flex h-full min-w-0 flex-1 items-center gap-1 rounded-lg text-start system-sm-regular disabled:cursor-not-allowed',
              isField
                ? hasSelection
                  ? 'ps-3 pe-1'
                  : 'ps-3 pe-2'
                : hasSelection
                  ? 'ps-2 pe-0.5'
                  : 'px-2',
            )}
          >
            {!isField && (
              <span className={cn(icon, 'size-4 shrink-0 text-text-tertiary')} aria-hidden />
            )}
            <span title={singleLabel} className="min-w-0 grow truncate">
              {summary}
            </span>
            {!hasSelection && <ComboboxIcon />}
          </ComboboxTrigger>
          {hasSelection && (
            <ComboboxClear
              tabIndex={0}
              aria-label={t(($) => $['export.clearFilter'], { ns: 'appLog', label })}
              onClick={() => triggerRef.current?.focus()}
            >
              <span className="i-ri-close-circle-fill size-3.5" aria-hidden />
            </ComboboxClear>
          )}
        </div>
      </div>
      <ComboboxPortal>
        <ComboboxPositioner anchor={anchorRef}>
          <ComboboxPopup
            aria-label={label}
            className={isField ? undefined : 'min-w-[min(26rem,var(--available-width))]'}
          >
            <ComboboxValue<Value, true>>
              {(selected) => (
                <ComboboxChips
                  className="block shrink-0"
                  aria-label={selected?.length ? selectedCountLabel : undefined}
                >
                  {searchBox}
                  {!!selected?.length && (
                    /* oxlint-disable-next-line jsx-a11y/no-static-element-interactions -- Preserve native scrollbar dragging inside ComboboxChips. */
                    <div
                      className="flex max-h-20 flex-wrap items-start gap-1 overflow-y-auto px-3 py-2"
                      onMouseDown={(event) => {
                        if (event.target === event.currentTarget) event.stopPropagation()
                      }}
                    >
                      {selected.map((item) => {
                        const key = getKey(item)
                        const name = getLabel(item) ?? key
                        return (
                          <ComboboxChip
                            key={key}
                            className="gap-0.5 rounded-lg pe-1"
                            aria-description={t(($) => $['export.identityRemoveHint'])}
                          >
                            <span title={name} className="min-w-0 truncate">
                              {name}
                            </span>
                            <ComboboxChipRemove
                              aria-label={t(($) => $['export.removeIdentity'], { name })}
                            />
                          </ComboboxChip>
                        )
                      })}
                    </div>
                  )}
                </ComboboxChips>
              )}
            </ComboboxValue>
            {children}
          </ComboboxPopup>
        </ComboboxPositioner>
      </ComboboxPortal>
    </>
  )
}

export function LogMultiSelectIndicator() {
  return (
    <span
      aria-hidden
      className="flex size-4 shrink-0 items-center justify-center rounded-sm border border-components-checkbox-border bg-components-checkbox-bg-unchecked shadow-xs shadow-shadow-shadow-3 in-data-selected:border-transparent in-data-selected:bg-components-checkbox-bg in-data-selected:text-components-checkbox-icon"
    >
      <ComboboxItemIndicator className="ms-0 text-current">
        <span className="i-ri-check-line size-3" />
      </ComboboxItemIndicator>
    </span>
  )
}
