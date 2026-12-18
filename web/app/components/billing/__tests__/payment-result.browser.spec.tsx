import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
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
} as const
const fake = setupFakeApi(() => ({
  console: {
    features: { get: () => sandbox },
    workspaces: { current: { summary: { get: () => workspace } } },
  },
}))

async function setup(url = '/?payment_type=billing&payment_result=succeeded') {
  const navigation = createTestNavigation({ url })
  const { NavigationProvider } = navigation
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    features: sandbox,
    systemFeatures: { deployment_edition: 'CLOUD' },
    currentWorkspace: workspace,
  })
  onTestFinished(() => queryClient.clear())
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
  const screen = await render(
    <StrictMode>
      <NavigationProvider>
        <Providers>
          <NuqsTestingAdapter>
            <WorkspaceCard />
          </NuqsTestingAdapter>
          <AppToaster timeout={0} />
          <PaymentResult />
        </Providers>
      </NavigationProvider>
    </StrictMode>,
  )
  const plan = () =>
    queryClient.getQueryData(consoleQuery.features.get.queryKey())?.billing.subscription.plan
  const waitForRefresh = () => expect.poll(() => queryClient.isFetching()).toBe(0)
  await waitForRefresh()
  return { navigation, plan, screen, waitForRefresh }
}

it('refreshes the shared plan on return and stops once the invoice has been fulfilled', async () => {
  fake.console.features.get.mockResolvedValueOnce(sandbox).mockResolvedValue(paid)
  fake.console.workspaces.current.summary.get.mockResolvedValueOnce(workspace).mockResolvedValue({
    ...workspace,
    plan: 'professional',
    credits: 5000,
  })
  const { navigation, plan, screen, waitForRefresh } = await setup()
  await expect
    .element(screen.getByRole('dialog', { name: 'common.actionMsg.paySucceeded' }))
    .toBeVisible()
  expect(navigation.url()).toBe('/')
  expect(navigation.router.replace).toHaveBeenCalledTimes(1)
  expect(fake.console.features.get).toHaveBeenCalledTimes(1)
  expect(plan()).toBe('sandbox')
  await expect.element(screen.getByText('SANDBOX')).toBeVisible()
  await vi.advanceTimersByTimeAsync(2000)
  await waitForRefresh()
  expect(plan()).toBe('professional')
  await vi.advanceTimersByTimeAsync(1)
  await expect.element(screen.getByText('pro')).toBeVisible()
  await vi.advanceTimersByTimeAsync(60000)
  expect(fake.console.features.get).toHaveBeenCalledTimes(2)
  expect(fake.console.workspaces.current.summary.get).toHaveBeenCalledTimes(2)
})

it('bounds retries when billing never reports a paid plan', async () => {
  const { plan, waitForRefresh } = await setup()
  for (const delay of [2000, 4000, 8000, 16000]) {
    await vi.advanceTimersByTimeAsync(delay)
    await waitForRefresh()
  }
  await vi.advanceTimersByTimeAsync(60000)
  expect(fake.console.features.get).toHaveBeenCalledTimes(5)
  expect(plan()).toBe('sandbox')
})

it('reports a cancelled checkout without refreshing the plan', async () => {
  const { navigation, screen } = await setup(
    '/?payment_type=billing&payment_result=cancelled&pricing=open',
  )
  await expect
    .element(screen.getByRole('dialog', { name: 'common.actionMsg.payCancelled' }))
    .toBeVisible()
  expect(navigation.url()).toBe('/?pricing=open')
  await vi.advanceTimersByTimeAsync(60000)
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
  await vi.advanceTimersByTimeAsync(1)
  await expect.element(screen.getByText('pro')).toBeVisible()
})

it('stops refreshing when the console unmounts', async () => {
  const { screen } = await setup()
  await screen.unmount()
  await vi.advanceTimersByTimeAsync(60000)
  expect(fake.console.features.get).toHaveBeenCalledTimes(1)
  expect(fake.console.workspaces.current.summary.get).toHaveBeenCalledTimes(1)
})

it('leaves ordinary console visits alone', async () => {
  const { navigation } = await setup('/?pricing=open')
  await vi.advanceTimersByTimeAsync(60000)
  expect(navigation.router.replace).not.toHaveBeenCalled()
  expect(fake.console.features.get).not.toHaveBeenCalled()
  expect(fake.console.workspaces.current.summary.get).not.toHaveBeenCalled()
})
