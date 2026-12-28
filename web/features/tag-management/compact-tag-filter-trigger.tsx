import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { SelectTrigger } from '@langgenius/dify-ui/select'
import { useEffect, useRef } from 'react'

type CompactTagFilterTriggerProps = {
  selectedLabels: string[]
  selectedCount: number
  label: string
  clearLabel: string
  onClear: () => void
}

export function CompactTagFilterTrigger({
  selectedLabels,
  selectedCount,
  label,
  clearLabel,
  onClear,
}: CompactTagFilterTriggerProps) {
  const triggerRef = useRef<HTMLButtonElement>(null)
  const shouldRestoreFocusRef = useRef(false)

  useEffect(() => {
    if (selectedCount || !shouldRestoreFocusRef.current) return

    shouldRestoreFocusRef.current = false
    triggerRef.current?.focus()
  }, [selectedCount])

  return (
    <div className="relative inline-flex h-7 max-w-32 shrink-0 items-center">
      <SelectTrigger
        ref={triggerRef}
        aria-label={label}
        className={cn(
          'h-7 w-auto max-w-32 justify-start gap-1 rounded-lg bg-transparent py-0 text-text-tertiary select-none hover:bg-state-base-hover focus-visible:bg-state-base-hover focus-visible:-outline-offset-2 data-placeholder:text-text-tertiary',
          !selectedCount && 'size-7 min-h-0 justify-center p-0 data-popup-open:bg-state-base-hover',
          !!selectedCount &&
            'border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg py-0.5 ps-1 pe-7 text-text-secondary shadow-xs shadow-shadow-shadow-3 hover:bg-components-button-secondary-bg-hover focus-visible:bg-components-button-secondary-bg-hover data-popup-open:bg-components-button-secondary-bg-hover',
        )}
      >
        <span className={cn('shrink-0', !!selectedCount && 'py-0.5 ps-0.5')}>
          <span
            aria-hidden
            className={cn(
              'i-ri-price-tag-3-line block size-4',
              !!selectedCount && 'text-text-secondary',
            )}
          />
        </span>
        {selectedCount > 0 ? (
          <span className="flex min-w-0 items-center gap-x-0.5 py-1 system-sm-medium">
            <span className="truncate text-text-secondary">
              {selectedLabels.slice(0, 2).join(',') || label}
            </span>
            {selectedCount > 2 ? (
              <span className="shrink-0 system-xs-medium text-text-tertiary">
                +{selectedCount - 2}
              </span>
            ) : null}
          </span>
        ) : null}
      </SelectTrigger>
      {selectedCount > 0 ? (
        <IconButton
          variant="ghost"
          size="md"
          aria-label={clearLabel}
          className="absolute inset-e-0.5 focus-visible:-outline-offset-2"
          onClick={() => {
            shouldRestoreFocusRef.current = true
            onClear()
          }}
        >
          <span aria-hidden className="i-ri-close-circle-fill size-4 text-text-quaternary" />
        </IconButton>
      ) : null}
    </div>
  )
}
