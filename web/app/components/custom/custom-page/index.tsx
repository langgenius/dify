import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import { contactSalesUrl } from '@/app/components/billing/config'
import { UpgradeBanner } from '@/app/components/billing/upgrade-banner'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import CustomWebAppBrand from '../custom-web-app-brand'

const CustomPage = () => {
  const { t } = useTranslation(['custom'])
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })
  const { data: billing } = useQuery(
    consoleQuery.features.get.queryOptions({
      enabled: deploymentEdition === 'CLOUD',
      select: (data) => ({
        plan: data.billing.subscription.plan,
        canReplaceLogo: data.can_replace_logo,
      }),
    }),
  )
  const showBillingTip = deploymentEdition === 'CLOUD' && billing?.canReplaceLogo === false
  const showContact =
    deploymentEdition === 'CLOUD' && (billing?.plan === 'professional' || billing?.plan === 'team')

  return (
    <div className="flex flex-col overflow-x-hidden">
      {showBillingTip && (
        <UpgradeBanner
          title={t(($) => $['upgradeTip.title'], { ns: 'custom' })}
          description={t(($) => $['upgradeTip.des'], { ns: 'custom' })}
          className="mb-1"
        />
      )}
      <CustomWebAppBrand />
      {showContact && (
        <div className="mt-6 pb-4 text-xs leading-5 wrap-anywhere text-text-quaternary">
          {t(($) => $['customize.prefix'], { ns: 'custom' })}
          <TextLink href={contactSalesUrl} target="_blank">
            {t(($) => $['customize.contactUs'], { ns: 'custom' })}
          </TextLink>
          {t(($) => $['customize.suffix'], { ns: 'custom' })}
        </div>
      )}
    </div>
  )
}

export default CustomPage
