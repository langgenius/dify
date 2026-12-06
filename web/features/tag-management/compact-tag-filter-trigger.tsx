import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { ComboboxTrigger } from '@langgenius/dify-ui/combobox'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useRef } from 'react'

type CompactTagFilterTriggerProps = {
  selectedLabels: string[]
  selectedCount: number
  label: string
  unresolvedSummary: string
  clearLabel: string
  onClear: () => void
}

export function CompactTagFilterTrigger({
  selectedLabels,
  selectedCount,
  label,
  unresolvedSummary,
  clearLabel,
  onClear,
}: CompactTagFilterTriggerProps) {
  const triggerRef = useRef<HTMLButtonElement>(null)
  const summary = selectedLabels.slice(0, 2).join(', ') || unresolvedSummary
  const overflow = selectedCount > 2 ? `+${selectedCount - 2}` : ''

  return (
    <div className="relative inline-flex h-7 max-w-32 shrink-0 items-center">
      <ComboboxTrigger
        ref={triggerRef}
        aria-label={selectedCount ? [summary, overflow, label].filter(Boolean).join(' ') : label}
        render={
          <Button
            variant="ghost"
            size="small"
            className={cn(
              'h-7 max-w-32 justify-start text-text-tertiary focus-visible:-outline-offset-2',
              !selectedCount && 'size-7 min-h-0 justify-center p-0',
              !!selectedCount &&
                'border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg py-0.5 ps-1 pe-7 shadow-xs shadow-shadow-shadow-3',
              !selectedCount && 'data-popup-open:bg-state-base-hover',
            )}
          />
        }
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
        {!!selectedCount && (
          <span className="flex min-w-0 items-center gap-x-0.5 py-1 system-sm-medium">
            {/* oxlint-disable-next-line dify/require-title-for-truncated-text -- The popup lists every selected tag in full. */}
            <span className="truncate text-text-secondary">{summary}</span>
            {overflow && (
              <span className="shrink-0 system-xs-medium text-text-tertiary">{overflow}</span>
            )}
          </span>
        )}
      </ComboboxTrigger>
      {!!selectedCount && (
        <IconButton
          variant="ghost"
          size="md"
          aria-label={clearLabel}
          className="absolute inset-e-0.5 focus-visible:-outline-offset-2"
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
