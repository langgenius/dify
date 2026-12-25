import { cn } from '@langgenius/dify-ui/cn'
import { useQueryState } from 'nuqs'
import { useTranslation } from 'react-i18next'
import {
  pricingQueryParamName,
  pricingQueryParser,
} from '@/app/components/billing/pricing/query-params'

type UpgradeBannerProps = {
  title: string
  description: string
  className?: string
}

export function UpgradeBanner({ title, description, className }: UpgradeBannerProps) {
  const { t } = useTranslation(['billing'])
  const [pricing, setPricing] = useQueryState(pricingQueryParamName, pricingQueryParser)

  return (
    <div
      className={cn(
        'flex flex-col gap-4 rounded-xl bg-linear-to-r from-components-input-border-active-prompt-1 to-components-input-border-active-prompt-2 p-4 ps-6 shadow-lg backdrop-blur-xs sm:flex-row sm:items-center sm:justify-between',
        className,
      )}
    >
      <div className="space-y-1 text-text-primary-on-surface">
        <h4 className="title-xl-semi-bold">{title}</h4>
        <div className="system-sm-regular">{description}</div>
      </div>
      <button
        type="button"
        className="flex h-10 w-30 shrink-0 items-center justify-center rounded-3xl border-none bg-components-panel-bg p-0 system-md-semibold text-text-accent shadow-xs hover:opacity-95"
        onClick={() => {
          if (pricing !== 'open') void setPricing('open')
        }}
      >
        {t(($) => $['upgradeBtn.encourageShort'], { ns: 'billing' })}
      </button>
    </div>
  )
}
