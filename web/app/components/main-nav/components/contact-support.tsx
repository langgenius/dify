import { MenuItem, MenuLinkItem } from '@langgenius/dify-ui/menu'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useQueryState } from 'nuqs'
import { useTranslation } from 'react-i18next'
import {
  pricingQueryParamName,
  pricingQueryParser,
} from '@/app/components/billing/pricing/query-params'
import {
  ExternalLinkIndicator,
  MenuItemContent,
} from '@/app/components/header/account-menu/menu-item-content'
import { generateMailToLink } from '@/app/components/header/utils/util'
import { SUPPORT_EMAIL_ADDRESS } from '@/config'
import { ExtensionSlot } from '@/extensions/slot'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'

type ContactSupportProps = {
  placement: 'menu' | 'sidebar'
  compact?: boolean
  showDivider?: boolean
}

export default function ContactSupport({
  placement,
  compact = false,
  showDivider = false,
}: ContactSupportProps) {
  const { t } = useTranslation(['billing', 'common'])
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const deploymentEdition = systemFeatures.deployment_edition
  const { data: plan } = useQuery(
    consoleQuery.features.get.queryOptions({
      enabled: deploymentEdition === 'CLOUD',
      select: (data) => data.billing.subscription.plan,
    }),
  )
  const [, setPricing] = useQueryState(pricingQueryParamName, pricingQueryParser)
  const label = t(($) => $['userProfile.contactSupport'], { ns: 'common' })

  if (placement === 'sidebar') {
    return (
      <ExtensionSlot name="main-nav.support-trigger" compact={compact} showDivider={showDivider} />
    )
  }

  if (deploymentEdition === 'CLOUD' && plan === 'sandbox') {
    return (
      <MenuItem className="h-8 gap-1 px-3 py-1" onClick={() => setPricing('open')}>
        <MenuItemContent
          iconClassName="i-ri-chat-smile-2-line text-text-disabled"
          label={<span className="text-text-disabled">{label}</span>}
          trailing={
            <span className="max-w-30 shrink-0 truncate px-1 system-xs-semibold-uppercase text-saas-dify-blue-accessible">
              {t(($) => $['upgradeBtn.encourageShort'], { ns: 'billing' })}
            </span>
          }
        />
      </MenuItem>
    )
  }

  if (deploymentEdition === 'CLOUD' || !SUPPORT_EMAIL_ADDRESS.trim()) return null

  return (
    <MenuLinkItem
      className="h-8 gap-1 px-3 py-1"
      href={generateMailToLink(SUPPORT_EMAIL_ADDRESS)}
      rel="noopener noreferrer"
      target="_blank"
    >
      <MenuItemContent
        iconClassName="i-ri-mail-send-line"
        label={t(($) => $['userProfile.emailSupport'], { ns: 'common' })}
        trailing={<ExternalLinkIndicator />}
      />
    </MenuLinkItem>
  )
}
