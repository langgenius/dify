import type { Locale } from '@/i18n/locale'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import Link from '@/next/link'

const PLAN_UPDATE_BLOG_PATH = '/blog/dify-cloud-plan-updates-december-2026'

const blogLocalePaths: Partial<Record<Locale, string>> = {
  'zh-Hans': '/zh',
  'ja-JP': '/ja',
  'ko-KR': '/ko',
  'de-DE': '/de',
}

export function PlanUpdateNotice() {
  const locale = useLocale()
  const { t } = useTranslation(['billing'])
  const blogUrl = `https://dify.ai${blogLocalePaths[locale] ?? ''}${PLAN_UPDATE_BLOG_PATH}`
  const message = t(($) => $['plansCommon.planUpdateNotice.message'], { ns: 'billing' })
  const cta = t(($) => $['plansCommon.planUpdateNotice.cta'], { ns: 'billing' })
  const needsSpace = !message.endsWith('。')

  return (
    <div className="flex w-full justify-center border-t border-divider-accent px-3 xl:px-10">
      <div className="flex max-w-[1680px] min-w-0 grow items-start gap-x-2 border-x border-divider-accent bg-state-accent-hover px-3 py-2.5 xl:items-center xl:px-6">
        <span
          aria-hidden="true"
          className="mt-0.5 i-ri-information-2-line size-4 shrink-0 text-saas-dify-blue-accessible xl:mt-0"
        />
        <p className="min-w-0 system-sm-regular text-text-secondary">
          <span>{message}</span>
          {needsSpace && ' '}
          <Link
            href={blogUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="group inline-flex items-baseline gap-x-0.5 rounded-xs system-sm-medium whitespace-nowrap text-saas-dify-blue-accessible focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
          >
            <span className="underline-offset-2 group-hover:underline">{cta}</span>
            <span
              aria-hidden="true"
              className="inline-block transition-transform duration-150 group-hover:translate-x-0.5"
            >
              →
            </span>
          </Link>
        </p>
      </div>
    </div>
  )
}
