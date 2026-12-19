import { focusManager } from '@tanstack/react-query'
import { NuqsAdapter } from 'nuqs/adapters/react'
import { StrictMode } from 'react'
import { render } from 'vitest-browser-react'
import { WorkspaceCard } from '@/app/components/main-nav/components/workspace-card'
import { AppToaster } from '@/app/notifications/app-toaster'
import { consoleQuery } from '@/service/console'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import { PaymentResult } from '../payment-result'

const sandbox = createFeaturesFixture({ billing: { subscription: { plan: 'sandbox' } } })
const paid = createFeaturesFixture({ billing: { subscription: { plan: 'professional' } } })
const workspace = {
  id: TEST_WORKSPACE_ID,
  name: 'Studio',
  role: 'owner',
  plan: 'sandbox',
  credits: 0,
  max_active_requests: 0,
} as const
const fake = setupFakeApi(() => ({
  console: {
    features: { get: () => sandbox },
    workspaces: { current: { summary: { get: () => workspace } } },
  },
}))

const currentUrl = () => window.location.pathname + window.location.search

async function setup(url = '/?payment_type=billing&payment_result=succeeded') {
  const originalUrl = window.location.href
  window.history.replaceState(null, '', url)
  onTestFinished(() => window.history.replaceState(null, '', originalUrl))
  const { NavigationProvider } = createTestNavigation({ url })
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    features: sandbox,
    systemFeatures: { deployment_edition: 'CLOUD' },
    currentWorkspace: workspace,
  })
  onTestFinished(() => queryClient.clear())
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
  const screen = await render(
    <StrictMode>
      <NavigationProvider>
        <Providers>
          <NuqsAdapter>
            <WorkspaceCard />
            <AppToaster timeout={0} />
            <PaymentResult />
          </NuqsAdapter>
        </Providers>
      </NavigationProvider>
    </StrictMode>,
  )
  const plan = () =>
    queryClient.getQueryData(consoleQuery.features.get.queryKey())?.billing.subscription.plan
  const waitForRefresh = () => expect.poll(() => queryClient.isFetching()).toBe(0)
  await waitForRefresh()
  return { plan, screen, waitForRefresh }
}

it('refreshes the shared plan on return and stops once the invoice has been fulfilled', async () => {
  fake.console.features.get.mockResolvedValueOnce(sandbox).mockResolvedValue(paid)
  fake.console.workspaces.current.summary.get.mockResolvedValueOnce(workspace).mockResolvedValue({
    ...workspace,
    plan: 'professional',
    credits: 5000,
  })
  const { plan, screen, waitForRefresh } = await setup()
  await expect
    .element(screen.getByRole('dialog', { name: 'common.actionMsg.paySucceeded' }))
    .toBeVisible()
  await expect.poll(currentUrl).toBe('/')
  expect(fake.console.features.get).toHaveBeenCalledTimes(1)
  expect(plan()).toBe('sandbox')
  await expect.element(screen.getByText('SANDBOX')).toBeVisible()
  await vi.advanceTimersByTimeAsync(2000)
  await waitForRefresh()
  expect(plan()).toBe('professional')
  await expect.element(screen.getByText('pro')).toBeVisible()
  await vi.advanceTimersByTimeAsync(60_000)
  expect(fake.console.features.get).toHaveBeenCalledTimes(2)
  expect(fake.console.workspaces.current.summary.get).toHaveBeenCalledTimes(2)
})

it('stops polling after 30 seconds and picks up late fulfillment on focus', async () => {
  const { plan, screen, waitForRefresh } = await setup()
  for (let elapsed = 2000; elapsed <= 30_000; elapsed += 2000) {
    await vi.advanceTimersByTimeAsync(2000)
    await waitForRefresh()
  }
  const featureReads = fake.console.features.get.mock.calls.length
  const summaryReads = fake.console.workspaces.current.summary.get.mock.calls.length
  expect(featureReads).toBeGreaterThan(1)
  expect(summaryReads).toBeGreaterThan(1)
  await vi.advanceTimersByTimeAsync(60_000)
  await waitForRefresh()
  expect(fake.console.features.get).toHaveBeenCalledTimes(featureReads)
  expect(fake.console.workspaces.current.summary.get).toHaveBeenCalledTimes(summaryReads)
  expect(plan()).toBe('sandbox')

  fake.console.features.get.mockResolvedValue(paid)
  fake.console.workspaces.current.summary.get.mockResolvedValue({
    ...workspace,
    plan: 'professional',
  })
  onTestFinished(() => focusManager.setFocused(undefined))
  focusManager.setFocused(false)
  focusManager.setFocused(true)
  await expect.poll(plan).toBe('professional')
  await expect.element(screen.getByText('pro')).toBeVisible()
})

it('reports a cancelled checkout without refreshing the plan', async () => {
  const { screen } = await setup('/apps?payment_type=billing&payment_result=cancelled&pricing=open')
  await expect
    .element(screen.getByRole('dialog', { name: 'common.actionMsg.payCancelled' }))
    .toBeVisible()
  await expect.poll(currentUrl).toBe('/apps?pricing=open')
  await vi.advanceTimersByTimeAsync(60_000)
  expect(fake.console.features.get).not.toHaveBeenCalled()
  expect(fake.console.workspaces.current.summary.get).not.toHaveBeenCalled()
})

it('retries a failed summary even when the features already show the paid plan', async () => {
  fake.console.features.get.mockResolvedValue(paid)
  fake.console.workspaces.current.summary.get
    .mockRejectedValueOnce(
      apiError({ status: 503, code: 'SERVICE_UNAVAILABLE', message: 'Unavailable' }),
    )
    .mockResolvedValue({ ...workspace, plan: 'professional' })
  const { screen, waitForRefresh } = await setup()
  await vi.advanceTimersByTimeAsync(2000)
  await waitForRefresh()
  await expect.element(screen.getByText('pro')).toBeVisible()
  expect(fake.console.features.get).toHaveBeenCalledTimes(1)
  expect(fake.console.workspaces.current.summary.get).toHaveBeenCalledTimes(2)
})

it('keeps refreshing features after the workspace badge updates on another console path', async () => {
  fake.console.features.get.mockResolvedValueOnce(sandbox).mockResolvedValue(paid)
  fake.console.workspaces.current.summary.get.mockResolvedValue({
    ...workspace,
    plan: 'professional',
  })
  const { plan, screen, waitForRefresh } = await setup(
    '/datasets?payment_type=billing&payment_result=succeeded&tag=docs',
  )
  await expect.poll(currentUrl).toBe('/datasets?tag=docs')
  await expect.element(screen.getByText('pro')).toBeVisible()
  expect(plan()).toBe('sandbox')
  await vi.advanceTimersByTimeAsync(2000)
  await waitForRefresh()
  expect(plan()).toBe('professional')
  expect(fake.console.workspaces.current.summary.get).toHaveBeenCalledTimes(1)
})

it('stops refreshing when the console unmounts', async () => {
  const { screen } = await setup()
  await screen.unmount()
  await vi.advanceTimersByTimeAsync(60_000)
  expect(fake.console.features.get).toHaveBeenCalledTimes(1)
  expect(fake.console.workspaces.current.summary.get).toHaveBeenCalledTimes(1)
})

it.each(['/?pricing=open', '/apps?provider_name=anthropic&payment_result=succeeded'])(
  'ignores visits without a billing callback at %s',
  async (url) => {
    const { screen } = await setup(url)
    await vi.advanceTimersByTimeAsync(60_000)
    expect(currentUrl()).toBe(url)
    await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
    expect(fake.console.features.get).not.toHaveBeenCalled()
    expect(fake.console.workspaces.current.summary.get).not.toHaveBeenCalled()
  },
)
