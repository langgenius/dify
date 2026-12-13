import type {
  GetWorkspacesCurrentHostedCreditsLedgerData,
  HostedCreditsLedgerEntry,
  HostedCreditsLedgerResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { I18nClientProvider } from '@/app/components/provider/i18n'
import billing from '@/i18n/locales/en-US/billing.json'
import common from '@/i18n/locales/en-US/common.json'
import workflow from '@/i18n/locales/en-US/workflow.json'
import { createMeteredBalanceFixture } from '@/test/console/current-workspace'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import BillingPage from '..'

vi.unmock('react-i18next')

const cursor = 'opaque/+cursor=='
const usage: HostedCreditsLedgerEntry = {
  id: 'usage-1',
  tenant_id: 'workspace-1',
  cycle_id: 'cycle-1',
  bucket: 'paid',
  entry_type: 'invocation_commit',
  source_type: 'hosted_invocation',
  source_id: 'invocation-1',
  unit_version: 'v2_micro_1e6',
  created_at: '2026-12-01T13:00:00Z',
  amount_delta: '-3152',
  balance_after: '99996848',
  display_amount_delta: '-0.003152',
  display_balance_after: '99.996848',
  invocation: {
    invocation_id: 'invocation-1',
    provider: 'langgenius/openai/openai',
    model_name: 'gpt-4o-mini',
    price_version_id: 'price-v1',
    actual_input_tokens: '42',
    actual_output_tokens: '12',
    reserved_amount: '5000',
    calculated_amount: '3152',
    actual_amount: '3152',
    released_amount: '1848',
    display_actual_amount: '0.003152',
    applied_input_rate: '0.150000',
    applied_output_rate: '0.600000',
  },
}
const offset: HostedCreditsLedgerEntry = {
  ...usage,
  id: 'offset-1',
  entry_type: 'debt_offset',
  source_type: 'hosted_cycle_debt_offset',
  amount_delta: '0',
  display_amount_delta: '0.000000',
  debt_offset_amount: '3019',
  display_debt_offset_amount: '0.003019',
  invocation: null,
}

const listLedger = vi.fn(
  (
    input: Pick<GetWorkspacesCurrentHostedCreditsLedgerData, 'query'> = {},
  ): HostedCreditsLedgerResponse => {
    if (input.query?.cursor === cursor)
      return { entries: [offset], has_more: false, next_cursor: '' }
    if (input.query?.entry_type === 'grant')
      return { entries: [], has_more: false, next_cursor: '' }
    return { entries: [usage], has_more: true, next_cursor: cursor }
  },
)
setupFakeApi({
  console: {
    billing: { invoices: { get: () => ({ url: 'https://billing.example.test' }) } },
    features: { vectorSpace: { get: () => ({ size: 0, limit: 10, usage_unknown: false }) } },
    workspaces: { current: { hostedCredits: { ledger: { get: listLedger } } } },
  },
})

async function renderBilling(metered: boolean) {
  const meteredBalance = createMeteredBalanceFixture({
    signed_balance: '-3019',
    display_signed_balance: '-0.003019',
    debt_amount: '3019',
    display_debt_amount: '0.003019',
    available_for_reserve: '0',
  })
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: 'CLOUD' },
    currentWorkspace: {
      role: 'owner',
      credits: 0,
      ...(metered ? { metered_balance: meteredBalance } : {}),
    },
    features: { billing: { subscription: { plan: 'team' } } },
  })
  onTestFinished(() => queryClient.clear())
  await render(
    <Providers>
      <I18nClientProvider locale="en-US" resource={{ 'en-US': { billing, common, workflow } }}>
        <NuqsTestingAdapter searchParams="?settings=billing">
          <BillingPage />
        </NuqsTestingAdapter>
      </I18nClientProvider>
    </Providers>,
  )
}

beforeEach(() => listLedger.mockClear())

it('shows debt and usage detail, appends cursor pages, and resets pagination on a filter change', async () => {
  await renderBilling(true)
  const wallet = page.getByRole('region', { name: 'AI Credits' })
  await expect.element(wallet.getByText('-0.003019', { exact: true })).toBeVisible()
  await expect.element(wallet.getByText(/0\.003019 Credits are owed/)).toBeVisible()
  expect(listLedger).not.toHaveBeenCalled()

  await wallet.getByRole('button', { name: 'Hosted Credits activity' }).click()
  const usageRow = wallet.getByRole('row', { name: /Model usage charge/ })
  await expect.element(usageRow.getByText('gpt-4o-mini')).toBeVisible()
  await expect.element(usageRow.getByText(/Input 42 .* Output 12 tokens/)).toBeVisible()
  await expect.element(usageRow.getByText('Price version price-v1')).toBeVisible()
  await expect.element(usageRow.getByText(/Input 0\.150000 .* Output 0\.600000/)).toBeVisible()
  await expect.element(usageRow.getByText('99.996848')).toBeVisible()

  await wallet.getByRole('button', { name: 'Load More' }).click()
  const offsetRow = wallet.getByRole('row', { name: /Debt offset/ })
  await expect.element(offsetRow.getByText('0.003019', { exact: true })).toBeVisible()
  await expect.element(offsetRow.getByText('0.000000', { exact: true })).not.toBeInTheDocument()
  await expect.element(usageRow).toBeVisible()
  expect(listLedger.mock.calls.at(-1)?.[0]?.query).toEqual({ limit: 20, cursor })

  await wallet.getByRole('combobox', { name: 'Activity type' }).selectOptions('grant')
  await expect.element(wallet.getByText('No Hosted Credits activity found.')).toBeVisible()
  await expect.element(usageRow).not.toBeInTheDocument()
  expect(listLedger.mock.calls.at(-1)?.[0]?.query).toEqual({ limit: 20, entry_type: 'grant' })
})

it('preserves the legacy Billing page when the workspace has no metered wallet', async () => {
  await renderBilling(false)
  await expect.element(page.getByRole('heading', { name: 'Team' })).toBeVisible()
  await expect.element(page.getByRole('region', { name: 'AI Credits' })).not.toBeInTheDocument()
  expect(listLedger).not.toHaveBeenCalled()
})
