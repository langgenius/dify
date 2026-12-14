import { useQueryState } from 'nuqs'
import {
  pricingQueryParamName,
  pricingQueryParser,
} from '@/app/components/billing/pricing/query-params'

export function useOpenPluginPricing() {
  const [pricing, setPricing] = useQueryState(pricingQueryParamName, pricingQueryParser)
  return () => {
    if (pricing !== 'open') void setPricing('open')
  }
}
