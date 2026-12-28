import type { Locale } from '@/i18n/locale'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { TextLink } from '@/app/components/base/text-link'

const websiteLocalePaths: Partial<Record<Locale, string>> = {
  'zh-Hans': '/zh',
  'ja-JP': '/ja',
  'ko-KR': '/ko',
  'de-DE': '/de',
}

export function PricingFooter() {
  const locale = useLocale()
  const pricingPageURL = `https://dify.ai${websiteLocalePaths[locale] ?? ''}/pricing/dify-cloud#compare`
  const { t } = useTranslation(['billing'])

  return (
    <div className="flex pt-6 font-[PricingInter,sans-serif] xl:px-6">
      <div className="flex min-w-0 grow flex-wrap items-center justify-between gap-4">
        <div className="flex min-w-0 flex-1 flex-col text-text-tertiary">
          <span className="system-md-regular">
            {t(($) => $['plansCommon.taxTip'], { ns: 'billing' })}
          </span>
        </div>
        <TextLink
          href={pricingPageURL}
          target="_blank"
          className="h-fit min-w-0 system-md-regular xl:shrink-0"
        >
          {t(($) => $['plansCommon.comparePlanAndFeatures'], { ns: 'billing' })}
        </TextLink>
      </div>
    </div>
  )
}
