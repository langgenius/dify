import { Button } from '@langgenius/dify-ui/button'
import { DialogClose } from '@langgenius/dify-ui/dialog'
import { useTranslation } from 'react-i18next'
import { UpgradeDialogContent } from '@/app/components/base/upgrade-dialog-content'
import UpgradeBtn from '@/app/components/billing/upgrade-btn'

export function EmailUpgradeDialogContent() {
  const { t } = useTranslation(['workflowHumanInput'])

  return (
    <UpgradeDialogContent
      className="w-145"
      iconClassName="i-ri-mail-send-fill"
      title={t(($) => $['nodes.humanInput.deliveryMethod.upgradeTip'], {
        ns: 'workflowHumanInput',
      })}
      description={t(($) => $['nodes.humanInput.deliveryMethod.upgradeTipContent'], {
        ns: 'workflowHumanInput',
      })}
      footer={
        <>
          <DialogClose render={<Button className="w-18" />}>
            {t(($) => $['nodes.humanInput.deliveryMethod.upgradeTipHide'], {
              ns: 'workflowHumanInput',
            })}
          </DialogClose>
          <UpgradeBtn isShort size="custom" className="h-8 w-23.25" />
        </>
      }
    />
  )
}
