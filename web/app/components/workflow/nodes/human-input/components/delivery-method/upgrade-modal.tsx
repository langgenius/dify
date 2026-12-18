import type { DialogProps } from '@langgenius/dify-ui/dialog'
import { Button } from '@langgenius/dify-ui/button'
import { DialogClose } from '@langgenius/dify-ui/dialog'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useQueryState } from 'nuqs'
import { useTranslation } from 'react-i18next'
import { PremiumBadgeButton } from '@/app/components/base/premium-badge'
import { UpgradeModal as BaseUpgradeModal } from '@/app/components/base/upgrade-modal'
import {
  pricingQueryParamName,
  pricingQueryParser,
} from '@/app/components/billing/pricing/query-params'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'

type UpgradeModalProps = Required<Pick<DialogProps, 'open' | 'onOpenChange'>>

export function UpgradeModal({ open, onOpenChange }: UpgradeModalProps) {
  const { t } = useTranslation(['billing', 'workflowHumanInput'])
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })
  const [, setPricing] = useQueryState(pricingQueryParamName, pricingQueryParser)
  const handleUpgrade = () => {
    setPricing('open')
  }

  return (
    <BaseUpgradeModal
      open={open}
      onOpenChange={onOpenChange}
      iconClassName="i-ri-mail-send-fill"
      title={t(($) => $['nodes.humanInput.deliveryMethod.upgradeTip'], {
        ns: 'workflowHumanInput',
      })}
      description={t(($) => $['nodes.humanInput.deliveryMethod.upgradeTipContent'], {
        ns: 'workflowHumanInput',
      })}
      classNames={{
        content: 'w-145',
      }}
      footer={
        <>
          <DialogClose render={<Button className="w-18" />}>
            {t(($) => $['nodes.humanInput.deliveryMethod.upgradeTipHide'], {
              ns: 'workflowHumanInput',
            })}
          </DialogClose>
          {deploymentEdition === 'CLOUD' && (
            <PremiumBadgeButton
              size="custom"
              color="blue"
              className="h-8 w-23.25"
              onClick={handleUpgrade}
            >
              <span
                aria-hidden="true"
                className="i-custom-public-common-sparkles-soft flex h-3.5 w-3.5 items-center [background-clip:content-box] [background-origin:content-box] [mask-clip:content-box] [mask-origin:content-box] py-px ps-0.75 text-components-premium-badge-indigo-text-stop-0"
              />
              <div className="system-sm-medium">
                <span className="p-1">
                  {t(($) => $['upgradeBtn.encourageShort'], { ns: 'billing' })}
                </span>
              </div>
            </PremiumBadgeButton>
          )}
        </>
      }
    />
  )
}
