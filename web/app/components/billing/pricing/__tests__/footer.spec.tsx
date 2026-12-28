import type { Locale } from '@/i18n/locale'
import { render, screen } from '@testing-library/react'
import { PricingFooter } from '../footer'

let locale: Locale = 'en-US'
vi.mock('#i18n', async (importOriginal) => ({
  ...(await importOriginal<typeof import('#i18n')>()),
  useLocale: () => locale,
}))

it.each<[Locale, string]>([
  ['en-US', ''],
  ['zh-Hans', '/zh'],
  ['ja-JP', '/ja'],
  ['ko-KR', '/ko'],
  ['de-DE', '/de'],
  ['fr-FR', ''],
])('links to the current website comparison pages for %s', (language, prefix) => {
  locale = language
  render(<PricingFooter />)
  const link = screen.getByRole('link', {
    name: 'billing.plansCommon.comparePlanAndFeatures common.operation.opensInNewTab',
  })
  expect(link).toHaveAttribute('href', `https://dify.ai${prefix}/pricing/dify-cloud#compare`)
})
