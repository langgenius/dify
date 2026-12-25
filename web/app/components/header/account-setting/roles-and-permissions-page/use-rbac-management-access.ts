import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useQueryState } from 'nuqs'
import {
  pricingQueryParamName,
  pricingQueryParser,
} from '@/app/components/billing/pricing/query-params'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'

export function useRbacManagementAccess() {
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })
  const isCloud = deploymentEdition === 'CLOUD'
  const { data: plan } = useQuery(
    consoleQuery.features.get.queryOptions({
      enabled: isCloud,
      select: (data) => data.billing.subscription.plan,
    }),
  )
  const [pricing, setPricing] = useQueryState(pricingQueryParamName, pricingQueryParser)

  const requiresUpgrade = isCloud && plan === 'sandbox'
  const canManage = !isCloud || plan === 'professional' || plan === 'team'

  return {
    canManage,
    requiresUpgrade,
    openPricing: () => {
      if (pricing !== 'open') void setPricing('open')
    },
  }
}
