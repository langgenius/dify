'use client'

import type { UpgradeDialogContentProps } from '@/app/components/base/upgrade-dialog-content'
import { Button } from '@langgenius/dify-ui/button'
import { DialogClose } from '@langgenius/dify-ui/dialog'
import { useTranslation } from 'react-i18next'
import { UpgradeDialogContent } from '@/app/components/base/upgrade-dialog-content'
import UpgradeBtn from '@/app/components/billing/upgrade-btn'

export type PlanUpgradeDialogContentProps = Omit<UpgradeDialogContentProps, 'footer'> & {
  loc?: string
  onUpgrade?: () => void
}

export function PlanUpgradeDialogContent({
  iconClassName = 'i-custom-vender-other-square-checklist',
  loc = 'trigger-events-limit-modal',
  onUpgrade,
  ...props
}: PlanUpgradeDialogContentProps) {
  const { t } = useTranslation(['billing'])

  return (
    <UpgradeDialogContent
      iconClassName={iconClassName}
      {...props}
      footer={
        <>
          <DialogClose render={<Button />}>
            {t(($) => $['triggerLimitModal.dismiss'], { ns: 'billing' })}
          </DialogClose>
          <DialogClose
            render={
              <UpgradeBtn
                size="custom"
                isShort
                onClick={onUpgrade}
                className="h-8! rounded-lg! px-2"
                labelKey="triggerLimitModal.upgrade"
                loc={loc}
              />
            }
          />
        </>
      }
    />
  )
}
