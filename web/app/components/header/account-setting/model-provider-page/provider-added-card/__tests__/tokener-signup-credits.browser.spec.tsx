import type { ModelProviderCreditsResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { render } from 'vitest-browser-react'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import QuotaPanel from '../quota-panel'

const legacy: ModelProviderCreditsResponse = {
  pool_type: 'trial',
  remaining_credits: 70,
  quota_limit: 100,
  quota_used: 30,
  is_exhausted: false,
  is_unlimited: false,
  exhausted_at: null,
  next_credit_reset_date: null,
}

const tokener: ModelProviderCreditsResponse = {
  ...legacy,
  pool_type: null,
  quota_limit: null,
  quota_used: null,
  remaining_credits: null,
  model_billing_source: 'tokener',
  tokener_bootstrap_status: 'pending',
}

const period = { start_date: '2026-11-01', end_date: '2026-11-18' }
const wallet = {
  tenant_id: '35cc64b8-426d-4aa6-982b-e842ada76217',
  currency: 'USD' as const,
  available_usd_micro: '1250000',
  balance_generated_at: '2026-11-18T04:00:00Z',
}

const fake = setupFakeApi({
  console: {
    trialModels: { get: () => ({ trial_models: [] }) },
    workspaces: { current: { modelProviders: { credits: { get: () => legacy } } } },
  },
})

async function renderQuota(response: ModelProviderCreditsResponse) {
  const getCredits = fake.console.workspaces.current.modelProviders.credits.get
  getCredits.mockReturnValue(response)
  const { queryClient, wrapper: Wrapper } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: 'CLOUD' },
  })
  onTestFinished(() => queryClient.clear())
  const queryKey = consoleQuery.workspaces.current.modelProviders.credits.get.queryKey()
  const screen = await render(
    <Wrapper>
      <QuotaPanel providers={[]} />
    </Wrapper>,
  )
  return {
    screen,
    async update(response: ModelProviderCreditsResponse) {
      getCredits.mockReturnValue(response)
      await queryClient.invalidateQueries({ queryKey, exact: true })
    },
  }
}

it('shows pending signup setup, then a real balance, without claiming unavailable usage is zero', async () => {
  const { screen, update } = await renderQuota(tokener)
  await expect.element(screen.getByText(/tokenerUsagePending/)).toBeVisible()
  await expect.element(screen.getByText(/quotaLabel/)).not.toBeInTheDocument()

  await update({
    ...tokener,
    tokener_bootstrap_status: 'ready',
    tokener_metering: {
      ...wallet,
      current_month: { ...period, status: 'unavailable', error_code: 'usage_unavailable' },
    },
  })
  await expect.element(screen.getByText('$1.25')).toBeVisible()
  await expect.element(screen.getByText(/tokenerMonthlyUsageUnavailable/)).toBeVisible()
  await expect.element(screen.getByText('$0.00')).not.toBeInTheDocument()

  await update({
    ...tokener,
    tokener_bootstrap_status: 'ready',
    tokener_metering: {
      ...wallet,
      current_month: { ...period, status: 'available', billed_usd_micro: '0', request_count: '0' },
      allowance: {
        window_id: 'legacy-allowance-window',
        source_ref: 'legacy-allowance-source',
        amount_usd_micro: '1000000',
        available_usd_micro: '750000',
        starts_at: '2026-11-01T00:00:00Z',
        ends_at: '2026-12-01T00:00:00Z',
      },
    },
  })
  await expect.element(screen.getByText('$0.00')).toBeVisible()
  await expect.element(screen.getByText(/tokenerAllowanceRemaining/)).toBeVisible()
  await expect.element(screen.getByText('$0.75')).toBeVisible()
  await expect.element(screen.getByText(/tokenerMonthlyUsageUnavailable/)).not.toBeInTheDocument()
})

it('shows the posted plan and purchased balance separately, without a combined total or an invented period', async () => {
  const { screen } = await renderQuota({
    ...tokener,
    tokener_bootstrap_status: 'ready',
    tokener_metering: {
      ...wallet,
      available_usd_micro: '9920720',
      current_month: {
        ...period,
        status: 'available',
        billed_usd_micro: '2230180',
        request_count: '1',
      },
      posted_plan_allowance: {
        version: 3,
        amount_usd_micro: '11150900',
        used_usd_micro: '2230180',
        available_usd_micro: '8920720',
      },
      purchased_available_usd_micro: '1000000',
    },
  })

  await expect.element(screen.getByText(/tokenerCurrentPlanCredits/)).toBeVisible()
  await expect.element(screen.getByText(/tokenerCreditsRemaining.*4,000.*5,000/)).toBeVisible()
  await expect.element(screen.getByText(/tokenerPlanCreditsUsed.*1,000/)).toBeVisible()
  await expect.element(screen.getByText(/tokenerPurchasedBalance/)).toBeVisible()
  await expect.element(screen.getByText('USD 1.00')).toBeVisible()
  await expect
    .element(screen.getByText(/tokenerAvailableUsd|tokenerBilledThisMonth|tokenerAllowancePeriod/))
    .not.toBeInTheDocument()
})

it('distinguishes unknown, zero, and signed purchased balances without recalculating used plan credits', async () => {
  const metering = {
    ...wallet,
    available_usd_micro: '0',
    current_month: { ...period, status: 'unavailable', error_code: 'usage_unavailable' },
    posted_plan_allowance: {
      version: 4,
      amount_usd_micro: '446036',
      used_usd_micro: '669054',
      available_usd_micro: '0',
    },
  } satisfies NonNullable<ModelProviderCreditsResponse['tokener_metering']>
  const response: ModelProviderCreditsResponse = {
    ...tokener,
    tokener_bootstrap_status: 'ready',
    tokener_metering: metering,
  }
  const { screen, update } = await renderQuota(response)
  await expect
    .element(screen.getByText(/tokenerCreditsRemaining.*"remaining":"0".*200/))
    .toBeVisible()
  await expect.element(screen.getByText(/tokenerPlanCreditsUsed.*300/)).toBeVisible()
  await expect.element(screen.getByText(/tokenerPurchasedBalance/)).not.toBeInTheDocument()

  await update({
    ...response,
    tokener_metering: { ...metering, purchased_available_usd_micro: '0' },
  })
  await expect.element(screen.getByText('USD 0.00')).toBeVisible()

  await update({
    ...response,
    tokener_metering: {
      ...metering,
      available_usd_micro: '-125000',
      purchased_available_usd_micro: '-125000',
    },
  })
  await expect.element(screen.getByText('-USD 0.125')).toBeVisible()
})

it('keeps the legacy credit panel for an existing workspace with no Tokener profile', async () => {
  const { screen } = await renderQuota(legacy)
  await expect.element(screen.getByText(/quotaLabel/)).toBeVisible()
  await expect.element(screen.getByText('30')).toBeVisible()
  await expect.element(screen.getByText('100')).toBeVisible()
  await expect.element(screen.getByText(/tokenerUsageLabel/)).not.toBeInTheDocument()
})
