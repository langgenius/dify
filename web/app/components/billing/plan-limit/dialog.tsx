'use client'

import type { DialogContentProps, DialogHandle } from '@langgenius/dify-ui/dialog'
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

export type PlanLimitDialogControlProps =
  | { open: boolean; onClose: () => void; handle?: never; defaultOpen?: never }
  | { handle: DialogHandle; defaultOpen?: boolean; open?: never; onClose?: never }

type PlanLimitDialogProps = {
  title: string
  description: ReactNode
  dismissLabel?: string
  backdropProps?: DialogContentProps['backdropProps']
  finalFocus?: DialogContentProps['finalFocus']
  upgradeLabelKey?: I18nKeysWithPrefix<'billing', 'upgradeBtn.'> | null
} & PlanLimitDialogControlProps

export function PlanLimitDialog({
  title,
  description,
  open,
  onClose,
  handle,
  defaultOpen,
  dismissLabel,
  backdropProps,
  finalFocus,
  upgradeLabelKey = 'upgradeBtn.plan',
}: PlanLimitDialogProps) {
  const descriptionId = useId()
  const { t } = useTranslation(['common'])
  const [pricing, setPricing] = useQueryState(pricingQueryParamName, pricingQueryParser)
  return (
    <Dialog
      handle={handle}
      open={open}
      defaultOpen={defaultOpen}
      onOpenChange={(nextOpen) => !nextOpen && onClose?.()}
    >
      <DialogContent
        aria-describedby={descriptionId}
        backdropProps={backdropProps}
        finalFocus={finalFocus}
      >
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
                if (handle) handle.close()
                else onClose()
                if (pricing !== 'open') void setPricing('open')
              }}
            />
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
