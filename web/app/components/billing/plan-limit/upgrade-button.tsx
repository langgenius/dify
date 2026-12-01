'use client'

import { Button } from '@langgenius/dify-ui/button'
import { useQueryState } from 'nuqs'
import {
  pricingQueryParamName,
  pricingQueryParser,
} from '@/app/components/billing/pricing/query-params'
import upgradeGlow from './upgrade-glow.svg'
import upgradeHighlight from './upgrade-highlight.svg'

export function PlanLimitUpgradeButton({
  children,
  onOpenPricing,
}: {
  children: string
  onOpenPricing?: () => void
}) {
  const [_pricing, setPricing] = useQueryState(pricingQueryParamName, pricingQueryParser)
  return (
    <Button
      variant="ghost"
      className="relative shrink-0 border border-components-premium-badge-blue-stroke-stop-0 bg-linear-97 from-components-input-border-active-prompt-1 to-components-input-border-active-prompt-2 px-2 text-components-premium-badge-blue-text-stop-0 shadow-xs hover:brightness-110 rtl:bg-linear-263"
      onClick={() => {
        onOpenPricing?.()
        void setPricing('open')
      }}
    >
      <img
        alt=""
        src={upgradeHighlight.src}
        width={upgradeHighlight.width}
        height={upgradeHighlight.height}
        className="pointer-events-none absolute -inset-s-px -top-px max-w-none"
      />
      <img
        alt=""
        src={upgradeGlow.src}
        width={upgradeGlow.width}
        height={upgradeGlow.height}
        className="pointer-events-none absolute -inset-e-11.25 -bottom-11.25 max-w-none"
      />
      <span aria-hidden className="relative i-custom-public-common-sparkles-soft size-3.5" />
      <span className="relative">{children}</span>
    </Button>
  )
}
