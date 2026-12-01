'use client'

import type { ReactNode } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { PlanLimitUpgradeButton } from './upgrade-button'

type PlanLimitDialogProps = {
  title: string
  description: ReactNode
  open: boolean
  dismissLabel?: string
  upgradeLabel?: string | null
  onClose: () => void
}

export function PlanLimitDialog({
  title,
  description,
  open,
  onClose,
  dismissLabel,
  upgradeLabel,
}: PlanLimitDialogProps) {
  const descriptionId = useId()
  const { t } = useTranslation(['billing', 'common'])
  return (
    <Dialog open={open} onOpenChange={(nextOpen) => !nextOpen && onClose()}>
      <DialogContent aria-describedby={descriptionId}>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <p id={descriptionId} className="system-md-regular text-text-secondary">
            {description}
          </p>
        </DialogHeader>
        <DialogFooter>
          <DialogClose render={<Button variant="secondary" />}>
            {dismissLabel ?? t(($) => $['operation.cancel'], { ns: 'common' })}
          </DialogClose>
          {upgradeLabel !== null && (
            <PlanLimitUpgradeButton onOpenPricing={onClose}>
              {upgradeLabel ?? t(($) => $['upgradeBtn.plan'], { ns: 'billing' })}
            </PlanLimitUpgradeButton>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
