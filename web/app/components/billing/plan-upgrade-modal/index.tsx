'use client'

import type { ReactNode } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { DialogClose } from '@langgenius/dify-ui/dialog'
import { useTranslation } from 'react-i18next'
import { UpgradeModal } from '@/app/components/base/upgrade-modal'
import UpgradeBtn from '@/app/components/billing/upgrade-btn'

type Props = {
  iconClassName?: string
  title: string
  description: string
  extraInfo?: ReactNode
  loc?: string
  onUpgrade?: () => void
}

export function PlanUpgradeModal({
  iconClassName = 'i-custom-vender-other-square-checklist',
  title,
  description,
  extraInfo,
  loc = 'trigger-events-limit-modal',
  onUpgrade,
}: Props) {
  const { t } = useTranslation(['billing'])

  return (
    <UpgradeModal
      iconClassName={iconClassName}
      title={title}
      description={description}
      extraInfo={extraInfo}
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
