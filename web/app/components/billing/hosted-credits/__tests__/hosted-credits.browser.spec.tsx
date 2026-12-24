import type {
  HostedCreditsAppsResponse,
  HostedCreditsLedgerEntryResponse,
  HostedCreditsLedgerResponse,
  MeteredCreditBalanceResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import ModelProviderPage from '@/app/components/header/account-setting/model-provider-page'
import billing from '@/i18n/locales/en-US/billing.json'
import common from '@/i18n/locales/en-US/common.json'
import modelProvider from '@/i18n/locales/en-US/model-provider.json'
import navigation from '@/i18n/locales/en-US/navigation.json'
import plugin from '@/i18n/locales/en-US/plugin.json'
import workflow from '@/i18n/locales/en-US/workflow.json'
import { consoleQuery } from '@/service/console'
import { createMeteredBalanceFixture } from '@/test/console/current-workspace'
import { createModelCreditsFixture, seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { I18nClientProvider } from '@/test/i18n-provider'

vi.unmock('react-i18next')

const cursor = 'opaque/+cursor=='
const appId = '921ed250-e285-4e80-8931-febe85371807'
const secondId = 'ae6f2888-1838-4295-8101-02d7547a7906'
const usage: HostedCreditsLedgerEntryResponse = {
  id: 'usage-1',
  tenant_id: 'workspace-1',
  cycle_id: 'cycle-1',
  app_name: 'Text Generator',
  app_id: secondId,
  bucket: 'paid',
  entry_type: 'invocation_commit',
  source_type: 'hosted_invocation',
  source_id: 'invocation-1',
  unit_version: 'v2_micro_1e6',
  created_at: '2026-11-05T03:03:05Z',
  amount_delta: '-35',
  balance_after: '1987654321',
  display_amount_delta: '-0.000035',
  display_balance_after: '1987.654321',
  invocation: {
    invocation_id: 'invocation-1',
    provider: 'langgenius/openai/openai',
    model_name: 'gpt-5.4-mini',
    price_version_id: 'private-price-v1',
    actual_input_tokens: '17',
    actual_output_tokens: '5',
    reserved_amount: '5000',
    calculated_amount: '35',
    actual_amount: '35',
    released_amount: '4965',
    display_actual_amount: '0.000035',
    applied_input_rate: '0.75',
    applied_output_rate: '4.5',
  },
}

function workspaceEntry(
  entry_type: HostedCreditsLedgerEntryResponse['entry_type'],
  detail_meta: Record<string, string>,
  delta: string,
) {
  return {
    ...usage,
    id: entry_type,
    entry_type,
    app_name: null,
    app_id: null,
    invocation: null,
    detail_meta,
    amount_delta: delta,
  }
}
const grant = workspaceEntry('grant', { plan: 'professional' }, '2500000000')
const history = [
  {
    ...workspaceEntry('debt_offset', { source: 'outstanding_balance' }, '0'),
    debt_offset_amount: '1000000',
  },
  workspaceEntry('cycle_rollover_debt', {}, '-2000000'),
  workspaceEntry('test_grant', { source: 'Test credits' }, '3000000'),
  {
    ...workspaceEntry('admin_adjust', { reason: 'Balance correction' }, '-512000000'),
    balance_after: '-20000',
  },
]
const balance = createMeteredBalanceFixture({
  signed_balance: '1987654321',
  effective_quota: '2500000000',
  period_end: '2026-11-09T00:00:00Z',
})
const updated = { ...createModelCreditsFixture(), metered_balance: balance }
const fake = setupFakeApi({
  console: {
    workspaces: {
      current: {
        summary: {
          get: () => ({
            id: 'workspace-1',
            name: 'Demo',
            role: 'owner',
            credits: 1987,
            plan: 'team',
            metered_balance: balance,
          }),
        },
        modelProviders: { credits: { get: () => updated } },
        plugin: {
          permission: {
            fetch: { get: () => ({ debug_permission: 'admins', install_permission: 'admins' }) },
          },
        },
        hostedCredits: {
          apps: {
            get: (input): HostedCreditsAppsResponse =>
              input?.query?.after
                ? { apps: { [secondId]: 'Text Generator' }, next_cursor: null }
                : { apps: { [appId]: 'Chat' }, next_cursor: appId },
          },
          ledger: {
            get: (input): HostedCreditsLedgerResponse => {
              const query = input?.query
              if (query?.cursor === cursor)
                return { entries: history, has_more: false, next_cursor: '' }
              if (query?.entry_type === 'grant' && query.app_id)
                return { entries: [], has_more: false, next_cursor: '' }
              if (query?.entry_type === 'grant')
                return { entries: [grant], has_more: false, next_cursor: '' }
              return { entries: [usage, grant], has_more: true, next_cursor: cursor }
            },
          },
        },
      },
    },
  },
})

const onUrlUpdate = vi.fn()
const view = page.getByRole('button', { name: 'View usage' })
const table = page.getByRole('table', { name: 'Recent activity' })
const wallet = page.getByRole('region', { name: 'AI Credits' })
const usageRow = table.getByRole('row', { name: /Model usage charge/ })
async function renderProvider({
  role = 'owner',
  initial = balance,
  search = '',
}: {
  role?: 'owner' | 'normal' | 'admin'
  initial?: MeteredCreditBalanceResponse | null
  search?: string
} = {}) {
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: 'CLOUD', enable_marketplace: false },
    currentWorkspace: { role, credits: 100, metered_balance: initial },
    workspacePermissionKeys: [],
    trialModels: [
      'langgenius/openai/openai',
      'langgenius/anthropic/anthropic',
      'langgenius/gemini/google',
      'langgenius/x/x',
      'langgenius/deepseek/deepseek',
    ],
  })
  seedModelProviderQueries(queryClient)
  queryClient.setQueryData(consoleQuery.workspaces.current.modelProviders.credits.get.queryKey(), {
    ...createModelCreditsFixture(),
    metered_balance: initial,
  })
  onTestFinished(() => queryClient.clear())
  await render(
    <Providers>
      <I18nClientProvider
        locale="en-US"
        resource={{ 'en-US': { billing, common, modelProvider, navigation, plugin, workflow } }}
      >
        <NuqsTestingAdapter searchParams={search} hasMemory onUrlUpdate={onUrlUpdate}>
          <ModelProviderPage
            searchText=""
            onSearchTextChange={vi.fn()}
            layout={({ heading, toolbar, body }) => (
              <>
                {heading && <h1>{heading}</h1>}
                {toolbar}
                {body}
              </>
            )}
          />
        </NuqsTestingAdapter>
      </I18nClientProvider>
    </Providers>,
  )
}

it('pushes usage in the same tab, refreshes both balances and the app selector, and returns to providers', async () => {
  await renderProvider({ initial: createMeteredBalanceFixture() })
  const current = fake.console.workspaces.current
  await expect.element(view).toBeVisible()
  expect(current.hostedCredits.ledger.get).not.toHaveBeenCalled()
  await view.click()
  await expect.element(table).toBeVisible()
  await expect.element(view).not.toBeInTheDocument()
  await expect.element(wallet.getByText('1,987.65')).toBeVisible()
  expect(onUrlUpdate).toHaveBeenCalledWith(
    expect.objectContaining({
      queryString: '?view=usage',
      options: expect.objectContaining({ history: 'push' }),
    }),
  )
  expect(current.summary.get).toHaveBeenCalledOnce()
  expect(current.modelProviders.credits.get).toHaveBeenCalledOnce()
  const selector = page.getByRole('combobox', { name: 'App' })
  await expect.element(selector).toBeEnabled()
  expect(current.hostedCredits.apps.get).toHaveBeenCalledTimes(2)
  fake.use({
    console: {
      workspaces: {
        current: {
          hostedCredits: {
            apps: { get: () => ({ apps: { [secondId]: 'Renamed app' }, next_cursor: null }) },
          },
        },
      },
    },
  })
  await page.getByRole('button', { name: 'Refresh' }).click()
  await expect.poll(() => current.hostedCredits.ledger.get.mock.calls.length).toBe(2)
  expect(current.summary.get).toHaveBeenCalledTimes(2)
  expect(current.modelProviders.credits.get).toHaveBeenCalledTimes(2)
  expect(current.hostedCredits.apps.get).toHaveBeenCalledTimes(3)
  await selector.click()
  await expect.element(page.getByRole('option', { name: 'Renamed app' })).toBeVisible()
  await expect.element(page.getByRole('option', { name: 'Chat' })).not.toBeInTheDocument()
  await userEvent.keyboard('{Escape}')
  await page.getByRole('button', { name: 'Model Provider' }).click()
  await expect.element(view).toBeVisible()
  await expect.element(table).not.toBeInTheDocument()
})

it('shows five columns, exact amounts, historical rates and a single expanded detail across cursor pages', async () => {
  await page.viewport(1100, 850)
  await renderProvider({ search: '?view=usage', role: 'admin' })
  await expect.element(table).toBeVisible()
  expect(
    table
      .getByRole('columnheader')
      .all()
      .map((header) => header.element().textContent),
  ).toEqual(['Time', 'App', 'Model', 'Activity', 'Credits'])
  await expect.element(usageRow.getByText('Nov 5 · 03:03')).toBeVisible()
  await expect.element(usageRow.getByText('Text Generator')).toBeVisible()
  await expect.element(usageRow.getByText('-0.000035')).toBeVisible()
  await usageRow.click()
  await expect.element(table.getByText('2026-11-05 03:03:05')).toBeVisible()
  await expect.element(table.getByText('1,987.654321')).toBeVisible()
  await expect.element(table.getByText(/OpenAI ·/)).toBeVisible()
  await expect.element(table.getByText('langgenius/openai/openai')).toBeVisible()
  await expect.element(table.getByText('17 tokens · 0.75 Credits / 1M tokens')).toBeVisible()
  await expect.element(table.getByText('5 tokens · 4.5 Credits / 1M tokens')).toBeVisible()
  await expect.element(table).not.toMatchTextContent(/Price version|private-price-v1/)
  await table.getByRole('button', { name: /Credit grant/ }).click()
  await expect.element(table.getByText('Professional plan allowance')).toBeVisible()
  await expect.element(table.getByText('+2,500.000000')).toBeVisible()
  await expect.element(table.getByText('langgenius/openai/openai')).not.toBeInTheDocument()
  await page.getByRole('button', { name: 'Load More' }).click()
  await expect.element(table.getByText('-1.000000')).toBeVisible()
  expect(fake.console.workspaces.current.hostedCredits.ledger.get).toHaveBeenLastCalledWith({
    query: { limit: 20, cursor },
  })
  for (const [label, source] of [
    [/Debt offset/, 'Outstanding balance'],
    [/Debt carried forward/, 'Previous cycle'],
    [/Test grant/, 'Test credits'],
    [/Adjustment/, 'Balance correction'],
  ] as const) {
    await table.getByRole('button', { name: label }).click()
    await expect.element(table.getByText(source)).toBeVisible()
    await expect.element(table.getByText('Balance after')).toBeVisible()
  }
  await expect.element(table.getByText('-0.020000')).toBeVisible()
  await table.getByRole('button', { name: /Adjustment/ }).click()
  await expect.element(table.getByText('Balance after')).not.toBeInTheDocument()
})

it('combines all filters, loads the next app page, collapses rows and restarts pagination when cleared', async () => {
  await renderProvider({ search: '?view=usage' })
  const { apps, ledger } = fake.console.workspaces.current.hostedCredits
  await page.getByRole('button', { name: 'Load More' }).click()
  await table.getByRole('button', { name: /Adjustment/ }).click()
  await expect.element(table.getByText('Balance correction')).toBeVisible()
  await page.getByRole('button', { name: 'All time' }).click()
  await page.getByRole('menuitem', { name: 'Last 7 days' }).click()
  await expect.element(usageRow).toBeVisible()
  await expect.element(table.getByText('Balance correction')).not.toBeInTheDocument()
  await expect.element(table.getByText('Adjustment')).not.toBeInTheDocument()
  await page.getByRole('combobox', { name: 'Activity' }).click()
  await page.getByRole('option', { name: 'Credit grant' }).click()
  await expect.element(usageRow).not.toBeInTheDocument()
  await page.getByRole('combobox', { name: 'App' }).click()
  await page.getByRole('option', { name: 'Text Generator' }).click()
  await expect.element(page.getByText('No matching activity')).toBeVisible()
  expect(apps.get).toHaveBeenLastCalledWith({ query: { limit: 100, after: appId } })
  expect(ledger.get).toHaveBeenLastCalledWith({
    query: {
      limit: 20,
      entry_type: 'grant',
      app_id: secondId,
      start_time: expect.stringMatching(/T00:00:00\.000Z$/),
      end_time: expect.stringMatching(/T23:59:59\.999999Z$/),
    },
  })
  await page.getByRole('button', { name: 'Clear filters' }).click()
  await expect.element(usageRow).toBeVisible()
  expect(ledger.get).toHaveBeenLastCalledWith({ query: { limit: 20 } })
  expect(fake.console.workspaces.current.modelProviders.credits.get).toHaveBeenCalledOnce()
})

it('keeps the applied list while editing or cancelling, and includes every microsecond of a single day', async () => {
  await renderProvider({ search: '?view=usage' })
  const ledger = fake.console.workspaces.current.hostedCredits.ledger.get
  await expect.element(usageRow).toBeVisible()
  const openRange = async (name: string) => {
    await page.getByRole('button', { name }).click()
    await page.getByRole('menuitem', { name: 'Custom range...' }).click()
  }
  await openRange('All time')
  const apply = page.getByRole('button', { name: 'Apply' })
  const start = page.getByLabelText('Start date')
  const end = page.getByLabelText('End date')
  await apply.click()
  await expect.element(page.getByRole('alert')).toHaveTextContent('Select a start and end date.')
  await start.fill('2025-01-03')
  await end.fill('2025-01-02')
  await apply.click()
  await expect
    .element(page.getByRole('alert'))
    .toHaveTextContent('The start date must be on or before the end date.')
  await end.fill('2099-01-01')
  await apply.click()
  await expect
    .element(page.getByRole('alert'))
    .toHaveTextContent('The end date cannot be after today.')
  expect(ledger).toHaveBeenCalledOnce()
  await end.fill('2025-01-03')
  await apply.click()
  await expect.element(usageRow).toBeVisible()
  expect(ledger).toHaveBeenLastCalledWith({
    query: {
      limit: 20,
      start_time: '2025-01-03T00:00:00.000Z',
      end_time: '2025-01-03T23:59:59.999999Z',
    },
  })
  const range = '2025-01-03 – 2025-01-03'
  await openRange(range)
  await start.fill('2024-12-31')
  await page.getByRole('button', { name: 'Cancel' }).click()
  await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
  await openRange(range)
  await expect.element(start).toHaveValue('2025-01-03')
  await userEvent.keyboard('{Escape}')
  await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
  await expect.element(page.getByRole('button', { name: range })).toBeVisible()
  expect(ledger).toHaveBeenCalledTimes(2)
})

it.each([
  { role: 'normal', initial: balance },
  { role: 'owner', initial: null },
] as const)(
  'denies a direct usage URL to a non-manager or non-metered workspace ($role)',
  async ({ role, initial }) => {
    await renderProvider({ search: '?view=usage', role, initial })
    await expect
      .element(page.getByPlaceholder(modelProvider['modelProvider.searchModels']))
      .toBeVisible()
    await expect.element(view).not.toBeInTheDocument()
    expect(fake.console.workspaces.current.hostedCredits.ledger.get).not.toHaveBeenCalled()
    expect(fake.console.workspaces.current.hostedCredits.apps.get).not.toHaveBeenCalled()
  },
)

it('shows the exact wallet values on hover with the paid reset date and an accessible progress bar', async () => {
  await renderProvider()
  await expect.element(wallet.getByText('Resets on Nov 9')).toBeVisible()
  await expect
    .element(wallet.getByRole('progressbar'))
    .toHaveAttribute('aria-valuenow', '20.49382716')
  for (const [label, exact] of [
    ['1,987.65', '1,987.654321 credits remaining'],
    ['512.35', '512.345679 credits used'],
    ['2,500', '2,500.000000 credits included'],
  ] as const) {
    await wallet.getByText(label).hover()
    await expect.element(page.getByText(exact)).toBeVisible()
  }
})

it('keeps the trial badge at depletion and exposes the signed debt without displaying negative remaining credits', async () => {
  await page.viewport(340, 800)
  await renderProvider({
    initial: {
      ...balance,
      bucket: 'trial',
      signed_balance: '-20000',
      exhausted_at: '2026-11-08T01:00:00Z',
    },
  })
  await expect.element(wallet.getByText('Trial')).toBeVisible()
  await expect.element(wallet.getByText('Ran out on Nov 8')).toBeVisible()
  await expect.element(wallet.getByText('0')).toBeVisible()
  await expect.element(wallet.getByText('Credits exhausted')).toBeVisible()
  await expect.element(wallet.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '100')
  await expect.element(wallet.getByText(/Resets on/)).not.toBeInTheDocument()
  await wallet.getByText('0.02 credits overage will be offset on next reset').hover()
  await expect.element(page.getByText('-0.020000')).toBeVisible()
  await expect.element(view).toBeVisible()
  expect(wallet.element().scrollWidth).toBeLessThanOrEqual(wallet.element().clientWidth)
})

it('warns at exactly ten percent for trial without displaying a reset date', async () => {
  await renderProvider({ initial: { ...balance, bucket: 'trial', signed_balance: '250000000' } })
  await expect.element(wallet.getByText('Trial')).toBeVisible()
  await expect.element(wallet.getByText('Low balance')).toBeVisible()
  await expect.element(wallet.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '90')
  await expect.element(wallet.getByText(/Resets on|Ran out/)).not.toBeInTheDocument()
})

it('keeps the paid reset date after exhaustion even with an exhaustion timestamp', async () => {
  await renderProvider({
    initial: { ...balance, signed_balance: '0', exhausted_at: '2026-11-08T01:00:00Z' },
  })
  await expect.element(wallet.getByText('Credits exhausted')).toBeVisible()
  await expect.element(wallet.getByText('Resets on Nov 9')).toBeVisible()
  await expect.element(wallet.getByText(/Trial|Ran out/)).not.toBeInTheDocument()
})

it('renders unlimited credit without a finite balance warning or bar', async () => {
  await renderProvider({ initial: { ...balance, is_unlimited: true, signed_balance: '0' } })
  await expect.element(wallet.getByText(common['license.unlimited'])).toBeVisible()
  await expect.element(wallet.getByRole('progressbar')).not.toBeInTheDocument()
  await expect.element(wallet.getByRole('status')).not.toBeInTheDocument()
})
