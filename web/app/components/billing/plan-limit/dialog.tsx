'use client'

import type { ReactNode } from 'react'
import type { I18nKeysWithPrefix } from '@/types/i18n'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useQueryState } from 'nuqs'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { pricingQueryParamName, pricingQueryParser } from '../pricing/query-params'
import UpgradeBtn from '../upgrade-btn'

type PlanLimitDialogProps = {
  title: string
  description: ReactNode
  open: boolean
  dismissLabel?: string
  upgradeLabelKey?: I18nKeysWithPrefix<'billing', 'upgradeBtn.'> | null
  onClose: () => void
}

export function PlanLimitDialog({
  title,
  description,
  open,
  onClose,
  dismissLabel,
  upgradeLabelKey = 'upgradeBtn.plan',
}: PlanLimitDialogProps) {
  const descriptionId = useId()
  const { t } = useTranslation(['common'])
  const [_pricing, setPricing] = useQueryState(pricingQueryParamName, pricingQueryParser)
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
          {upgradeLabelKey !== null && (
            <UpgradeBtn
              size="custom"
              labelKey={upgradeLabelKey}
              className="h-8 rounded-lg px-2"
              onClick={() => {
                onClose()
                void setPricing('open')
              }}
            />
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
