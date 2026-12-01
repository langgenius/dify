'use client'

import type { ReactNode } from 'react'
import type { AppIconProps } from '@/app/components/base/app-icon'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useState } from 'react'
import AppIcon from '@/app/components/base/app-icon'

type RetentionCandidate = Readonly<{
  id: string
  name: string
  type: string
  icon: AppIconProps['icon']
}>

type AppRetentionDialogProps = Readonly<{
  open: boolean
  onOpenChange: (open: boolean) => void
  onConfirm: (ids: string[]) => void
  candidates: readonly RetentionCandidate[]
  defaultSelectedIds: readonly string[]
  limit: number
  filters: ReactNode
  labels: {
    title: string
    description: string
    warning: string
    deadline: string
    close: string
    confirm: string
    count: (count: number) => string
    selection: (count: number, limit: number) => string
  }
}>

type AppRetentionFormProps = Omit<AppRetentionDialogProps, 'open' | 'onOpenChange'>

function AppRetentionForm({
  candidates,
  defaultSelectedIds,
  filters,
  labels,
  limit,
  onConfirm,
}: AppRetentionFormProps) {
  const [selectedIds, setSelectedIds] = useState(() => new Set(defaultSelectedIds))
  const isAtLimit = selectedIds.size >= limit
  return (
    <form
      className="contents"
      onSubmit={(event) => {
        event.preventDefault()
        if (selectedIds.size > 0 && selectedIds.size <= limit) onConfirm([...selectedIds])
      }}
    >
      <header className="flex shrink-0 flex-col gap-0.5 px-6 pe-14 pt-6 pb-3">
        <DialogTitle>{labels.title}</DialogTitle>
        <DialogDescription>{labels.description}</DialogDescription>
        <DialogHeaderCloseButton aria-label={labels.close} />
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-5">
        <div className="relative isolate mb-4 flex items-start gap-2 overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur p-3 shadow-xs">
          <div
            aria-hidden
            className="pointer-events-none absolute inset-0 -z-1 bg-linear-130 from-components-badge-status-light-normal-halo from-13% to-background-gradient-mask-transparent opacity-40 rtl:bg-linear-230"
          />
          <span aria-hidden className="i-ri-information-fill size-4 shrink-0 text-text-accent" />
          <div>
            <p className="system-xs-medium text-text-primary">{labels.warning}</p>
            <p className="system-xs-regular text-text-secondary">{labels.deadline}</p>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">{filters}</div>
        <p className="mt-4 mb-1 px-3 system-sm-medium text-text-secondary">
          {labels.count(candidates.length)}
        </p>
        <ul>
          {candidates.map((candidate) => {
            const checked = selectedIds.has(candidate.id)
            const disabled = !checked && isAtLimit
            return (
              <li key={candidate.id}>
                <label
                  className={cn(
                    'flex min-h-13.5 items-center gap-3 rounded-lg px-3 py-2',
                    disabled ? 'opacity-40' : 'cursor-pointer hover:bg-state-base-hover',
                  )}
                >
                  <Checkbox
                    checked={checked}
                    disabled={disabled}
                    onCheckedChange={(nextChecked) => {
                      setSelectedIds((current) => {
                        if (nextChecked && current.size >= limit) return current
                        const next = new Set(current)
                        if (nextChecked) next.add(candidate.id)
                        else next.delete(candidate.id)
                        return next
                      })
                    }}
                  />
                  <AppIcon icon={candidate.icon} size="small" />
                  <span className="flex min-w-0 flex-col">
                    <span className="system-sm-medium wrap-break-word text-text-primary">
                      {candidate.name}
                    </span>
                    <span className="system-xs-regular text-text-secondary">{candidate.type}</span>
                  </span>
                </label>
              </li>
            )
          })}
        </ul>
      </div>
      <footer className="flex shrink-0 items-center justify-between gap-2 border-t border-divider-subtle px-6 py-4">
        <p role="status" className="ps-3 system-sm-medium text-text-primary">
          {labels.selection(selectedIds.size, limit)}
        </p>
        <Button
          type="submit"
          variant="primary"
          disabled={selectedIds.size === 0 || selectedIds.size > limit}
        >
          {labels.confirm}
        </Button>
      </footer>
    </form>
  )
}

export function AppRetentionDialog({ open, onOpenChange, ...formProps }: AppRetentionDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="w-188 overflow-hidden">
        <AppRetentionForm {...formProps} />
      </DialogContent>
    </Dialog>
  )
}
