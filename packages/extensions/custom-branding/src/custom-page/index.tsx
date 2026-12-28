import { contactSalesUrl, UpgradeBanner } from '@dify/web-sdk/billing'
import { consoleQuery } from '@dify/web-sdk/console'
import { systemFeaturesQueryOptions } from '@dify/web-sdk/state'
import { TextLink } from '@dify/web-sdk/ui'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import CustomWebAppBrand from '../custom-web-app-brand'

const CustomPage = () => {
  const { t } = useTranslation(['customBranding'])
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
          title={t(($) => $['upgradeTip.title'], { ns: 'customBranding' })}
          description={t(($) => $['upgradeTip.des'], { ns: 'customBranding' })}
          className="mb-1"
        />
      )}
      <CustomWebAppBrand />
      {showContact && (
        <div className="mt-6 pb-4 text-xs leading-5 wrap-anywhere text-text-quaternary">
          {t(($) => $['customize.prefix'], { ns: 'customBranding' })}
          <TextLink href={contactSalesUrl} target="_blank">
            {t(($) => $['customize.contactUs'], { ns: 'customBranding' })}
          </TextLink>
          {t(($) => $['customize.suffix'], { ns: 'customBranding' })}
        </div>
      )}
    </div>
  )
}

export default CustomPage
