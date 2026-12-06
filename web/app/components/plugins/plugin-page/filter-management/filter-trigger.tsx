import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { ComboboxTrigger } from '@langgenius/dify-ui/combobox'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useRef } from 'react'

type FilterTriggerProps = {
  selectedLabels: string[]
  placeholder: string
  label: string
  clearLabel: string
  onClear: () => void
}

export function FilterTrigger({
  selectedLabels,
  placeholder,
  label,
  clearLabel,
  onClear,
}: FilterTriggerProps) {
  const triggerRef = useRef<HTMLButtonElement>(null)
  const selectedCount = selectedLabels.length
  const summary = selectedLabels.slice(0, 2).join(', ')
  const overflow = selectedCount > 2 ? `+${selectedCount - 2}` : ''

  return (
    <div className="relative inline-flex h-8 items-center">
      <ComboboxTrigger
        ref={triggerRef}
        aria-label={
          selectedCount ? [summary, overflow, label].filter(Boolean).join(' ') : placeholder
        }
        render={
          <Button
            variant="ghost"
            size="medium"
            className={cn(
              'h-8 rounded-lg bg-components-input-bg-normal px-2 py-1 text-text-tertiary select-none hover:bg-state-base-hover-alt focus-visible:-outline-offset-2',
              !!selectedCount && 'pe-8 text-text-secondary',
              'data-popup-open:bg-state-base-hover',
            )}
          />
        }
      >
        <span className="flex items-center p-1 system-sm-medium">
          {selectedCount ? summary : placeholder}
          {overflow && <span className="ms-1 system-xs-medium text-text-tertiary">{overflow}</span>}
        </span>
        {!selectedCount && <span aria-hidden className="i-ri-arrow-down-s-line size-4" />}
      </ComboboxTrigger>
      {!!selectedCount && (
        <IconButton
          variant="ghost"
          size="md"
          aria-label={clearLabel}
          className="absolute inset-e-1 focus-visible:-outline-offset-2"
          onClick={() => {
            onClear()
            triggerRef.current?.focus()
          }}
        >
          <span aria-hidden className="i-ri-close-circle-fill size-4 text-text-quaternary" />
        </IconButton>
      )}
    </div>
  )
}
