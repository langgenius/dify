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
let exhaustedAt: number | null
let poolType: 'paid' | 'trial'

setupFakeApi({
  console: {
    workspaces: {
      current: {
        modelProviders: {
          credits: {
            get: () => ({
              exhausted_at: exhaustedAt,
              is_exhausted: remaining === 0,
              is_unlimited: false,
              next_credit_reset_date: poolType === 'paid' ? Date.UTC(2026, 10, 9) / 1000 : null,
              pool_type: poolType,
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
  { pool: 'paid', credits: 1001, lowBalance: false, timestamp: null, detail: 'Reset on Nov 9' },
  { pool: 'paid', credits: 1000, lowBalance: true, timestamp: null, detail: 'Reset on Nov 9' },
  { pool: 'paid', credits: 0, lowBalance: false, timestamp: null, detail: 'Reset on Nov 9' },
  {
    pool: 'paid',
    credits: 0,
    lowBalance: false,
    timestamp: Date.UTC(2026, 10, 7) / 1000,
    detail: 'Reset on Nov 9',
  },
  { pool: 'trial', credits: 1001, lowBalance: false, timestamp: null, detail: 'Trial' },
  { pool: 'trial', credits: 0, lowBalance: false, timestamp: null, detail: null },
  {
    pool: 'trial',
    credits: 0,
    lowBalance: false,
    timestamp: Date.UTC(2026, 10, 7) / 1000,
    detail: 'Ran out on Nov 7',
  },
] as const)(
  'shows the $pool balance and header detail "$detail" with $credits credits left',
  async ({ pool, credits, lowBalance, timestamp, detail }) => {
    poolType = pool
    remaining = credits
    exhaustedAt = timestamp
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

    const headerDetails = screen.getByText(/^(Trial|Reset on Nov 9|Ran out on Nov 7)$/)
    expect(headerDetails.elements().map((label) => label.textContent)).toEqual(
      detail ? [detail] : [],
    )

    const balanceLabels = screen.getByText(/^(Low balance|Credits exhausted)$/)
    const visibleLabels = balanceLabels.elements().map((label) => label.textContent)
    expect(visibleLabels).toEqual(lowBalance ? ['Low balance'] : [])
  },
)
