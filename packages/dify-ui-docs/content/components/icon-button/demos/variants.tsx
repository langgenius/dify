import { IconButton } from '@langgenius/dify-ui/icon-button'
import * as React from 'react'

const defaultVariants = [
  { variant: 'default', label: 'Edit (default)', icon: 'i-ri-edit-line' },
  { variant: 'primary', label: 'Create (primary)', icon: 'i-ri-add-line' },
  { variant: 'secondary', label: 'Refresh (secondary)', icon: 'i-ri-refresh-line' },
  { variant: 'tertiary', label: 'Filter (tertiary)', icon: 'i-ri-filter-3-line' },
  { variant: 'ghost', label: 'Expand (ghost)', icon: 'i-ri-expand-diagonal-line' },
] as const

const accentVariants = [
  { variant: 'secondary-accent', label: 'Share (secondary-accent)', icon: 'i-ri-share-line' },
  {
    variant: 'ghost-accent',
    label: 'Generate with AI (ghost-accent)',
    icon: 'i-ri-sparkling-line',
  },
] as const

const destructiveVariants = [
  { variant: 'default', label: 'Delete (default destructive)' },
  { variant: 'primary', label: 'Delete (primary destructive)' },
  { variant: 'secondary', label: 'Delete (secondary destructive)' },
  { variant: 'tertiary', label: 'Delete (tertiary destructive)' },
  { variant: 'ghost', label: 'Delete (ghost destructive)' },
] as const

const disabledVariants = [
  { variant: 'default', label: 'Disabled (default)' },
  { variant: 'primary', label: 'Disabled (primary)' },
  { variant: 'secondary', label: 'Disabled (secondary)' },
  { variant: 'tertiary', label: 'Disabled (tertiary)' },
] as const

export function IconButtonVariantsDemo() {
  const defaultId = React.useId()
  const accentId = React.useId()
  const destructiveId = React.useId()
  const disabledId = React.useId()

  return (
    <div className="flex w-full max-w-md flex-col gap-5">
      <div role="group" aria-labelledby={defaultId} className="flex flex-col gap-2.5">
        <span id={defaultId} className="system-xs-medium text-text-tertiary">
          Default
        </span>
        <div className="flex flex-wrap items-start gap-x-5 gap-y-4">
          {defaultVariants.map(({ variant, label, icon }) => (
            <div key={variant} className="flex flex-col items-center gap-1.5">
              <IconButton aria-label={label} size="lg" variant={variant}>
                <span aria-hidden="true" className={`${icon} size-4`} />
              </IconButton>
              <span className="font-mono system-xs-regular text-text-tertiary">{variant}</span>
            </div>
          ))}
        </div>
      </div>

      <div role="group" aria-labelledby={accentId} className="flex flex-col gap-2.5">
        <span id={accentId} className="system-xs-medium text-text-tertiary">
          Accent
        </span>
        <div className="flex flex-wrap items-start gap-x-5 gap-y-4">
          {accentVariants.map(({ variant, label, icon }) => (
            <div key={variant} className="flex flex-col items-center gap-1.5">
              <IconButton aria-label={label} size="lg" variant={variant}>
                <span aria-hidden="true" className={`${icon} size-4`} />
              </IconButton>
              <span className="font-mono system-xs-regular text-text-tertiary">{variant}</span>
            </div>
          ))}
        </div>
      </div>

      <div role="group" aria-labelledby={destructiveId} className="flex flex-col gap-2.5">
        <span id={destructiveId} className="system-xs-medium text-text-tertiary">
          Destructive
        </span>
        <div className="flex flex-wrap items-start gap-x-5 gap-y-4">
          {destructiveVariants.map(({ variant, label }) => (
            <div key={variant} className="flex flex-col items-center gap-1.5">
              <IconButton aria-label={label} size="lg" variant={variant} tone="destructive">
                <span aria-hidden="true" className="i-ri-delete-bin-line size-4" />
              </IconButton>
              <span className="font-mono system-xs-regular text-text-tertiary">{variant}</span>
            </div>
          ))}
        </div>
      </div>

      <div role="group" aria-labelledby={disabledId} className="flex flex-col gap-2.5">
        <span id={disabledId} className="system-xs-medium text-text-tertiary">
          Disabled
        </span>
        <div className="flex flex-wrap items-start gap-x-5 gap-y-4">
          {disabledVariants.map(({ variant, label }) => (
            <div key={variant} className="flex flex-col items-center gap-1.5">
              <IconButton aria-label={label} size="lg" variant={variant} disabled>
                <span aria-hidden="true" className="i-ri-add-line size-4" />
              </IconButton>
              <span className="font-mono system-xs-regular text-text-tertiary">{variant}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
