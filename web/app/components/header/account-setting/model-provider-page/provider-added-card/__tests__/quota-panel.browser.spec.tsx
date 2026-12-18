import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { render } from 'vitest-browser-react'
import common from '@/i18n/locales/en-US/common.json'
import modelProvider from '@/i18n/locales/en-US/model-provider.json'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import QuotaPanel from '../quota-panel'

vi.unmock('react-i18next')

const limit = 10_000
let remaining: number

setupFakeApi({
  console: {
    workspaces: {
      current: {
        modelProviders: {
          credits: {
            get: () => ({
              exhausted_at: null,
              is_exhausted: remaining === 0,
              is_unlimited: false,
              next_credit_reset_date: Date.UTC(2026, 10, 9) / 1000,
              pool_type: 'paid',
              quota_limit: limit,
              quota_used: limit - remaining,
              remaining_credits: remaining,
            }),
          },
        },
      },
    },
  },
})

it.each([
  { credits: 1001, status: null },
  { credits: 1000, status: 'Low balance' },
  { credits: 0, status: 'Credits exhausted' },
])(
  'shows the correct balance status and usage with $credits credits left',
  async ({ credits, status }) => {
    remaining = credits
    const { wrapper: ConsoleProvider, queryClient } = createConsoleQueryWrapper({
      systemFeatures: { deployment_edition: 'CLOUD' },
    })
    onTestFinished(() => queryClient.clear())
    const i18n = createInstance()
    await i18n.init({
      lng: 'en-US',
      keySeparator: false,
      resources: { 'en-US': { common, modelProvider } },
    })

    const screen = await render(
      <I18nextProvider i18n={i18n}>
        <ConsoleProvider>
          <QuotaPanel providers={[]} />
        </ConsoleProvider>
      </I18nextProvider>,
    )

    const meter = screen.getByRole('meter', { name: 'AI CREDITS' })
    await expect.element(meter).toHaveAttribute('aria-valuenow', String(limit - credits))
    await expect.element(meter).toHaveAttribute('aria-valuemax', String(limit))
    await expect.element(screen.getByText(`${limit - credits} used`, { exact: true })).toBeVisible()
    const balance = screen.getByRole('paragraph').filter({ hasText: 'credits remaining' })
    await expect.element(balance.getByText(String(credits), { exact: true })).toBeVisible()
    await expect.element(screen.getByText('Reset on Nov 9')).toBeVisible()

    const balanceLabels = screen.getByText(/^(Low balance|Credits exhausted)$/)
    const visibleLabels = balanceLabels.elements().map((label) => label.textContent)
    expect(visibleLabels).toEqual(status ? [status] : [])
  },
)
