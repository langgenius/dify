import type { Locale } from '@/i18n/locale'
import { render, screen } from '@testing-library/react'
import { PlanUpdateNotice } from '../plan-update-notice'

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
])('links to the plan update blog post in a new tab for %s', (language, prefix) => {
  locale = language
  render(<PlanUpdateNotice />)

  const link = screen.getByRole('link', { name: 'billing.plansCommon.planUpdateNotice.cta' })
  expect(link).toHaveAttribute(
    'href',
    `https://dify.ai${prefix}/blog/dify-cloud-plan-updates-december-2026`,
  )
  expect(link).toHaveAttribute('target', '_blank')
  expect(link).toHaveAttribute('rel', 'noopener noreferrer')
  expect(screen.getByText('billing.plansCommon.planUpdateNotice.message')).toBeInTheDocument()
})
