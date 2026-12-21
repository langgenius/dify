import { atom, useSetAtom } from 'jotai'
import { pricingQueryGroup } from '@/app/components/billing/pricing/query-params'

const openPluginPricingAtom = atom(null, (get, set) => {
  const pricing = pricingQueryGroup.fields.pricing
  if (get(pricing) !== 'open') void set(pricing, 'open')
})

export function useOpenPluginPricing() {
  return useSetAtom(openPluginPricingAtom)
}
