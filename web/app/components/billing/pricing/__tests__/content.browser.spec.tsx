import type { consoleClient } from '@/service/console'
import { Dialog } from '@langgenius/dify-ui/dialog'
import { render } from 'vitest-browser-react'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { PricingContent } from '../content'

const fake = setupFakeApi(() => ({
  console: {
    features: { get: () => createFeaturesFixture() },
    account: {
      education: {
        get: () => ({
          is_student: false,
          allow_refresh: false,
          can_redeem_discount: false,
          expire_at: null,
          result: false,
        }),
      },
    },
  },
}))

async function setup(options: Parameters<typeof createConsoleQueryWrapper>[0] = {}) {
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    currentWorkspace: { role: 'owner' },
    features: null,
    ...options,
  })
  onTestFinished(() => queryClient.clear())
  return render(
    <Providers>
      <Dialog>
        <PricingContent />
      </Dialog>
    </Providers>,
  )
}

const isBusy = (container: HTMLElement) => container.querySelector('[aria-busy="true"]') !== null

it('keeps prices and interval selection available and holds purchases back while features load', async () => {
  const request = createDeferred<Awaited<ReturnType<typeof consoleClient.features.get>>>()
  fake.console.features.get.mockReturnValue(request.promise)
  const screen = await setup()
  await expect.poll(() => isBusy(screen.container)).toBe(true)
  await expect
    .element(
      screen.getByRole('link', {
        name: 'billing.plansCommon.comparePlanAndFeatures common.operation.opensInNewTab',
      }),
    )
    .toBeVisible()
  await expect.element(screen.getByText('$59', { exact: true })).toBeInTheDocument()
  await screen.getByRole('radio', { name: /billing\.pricing\.annually/ }).click()
  await expect.element(screen.getByText('$590', { exact: true })).toBeInTheDocument()
  await expect
    .element(screen.getByRole('button', { name: 'billing.plansCommon.upgradeToProfessional' }))
    .not.toBeInTheDocument()
  request.resolve(createFeaturesFixture({ billing: { subscription: { plan: 'team' } } }))
  await expect
    .element(screen.getByRole('button', { name: 'billing.plansCommon.manageSubscription' }))
    .toBeEnabled()
  expect(isBusy(screen.container)).toBe(false)
})

it('shows the payable annual or monthly price for the selected named interval', async () => {
  const screen = await setup({ features: {} })
  const intervals = screen.getByRole('radiogroup', { name: 'billing.pricing.billingInterval' })
  await intervals.getByRole('radio', { name: /billing\.pricing\.annually/ }).click()
  await expect.element(screen.getByText('$590', { exact: true })).toBeInTheDocument()
  await expect.element(screen.getByText('$1590', { exact: true })).toBeInTheDocument()
  await expect.element(screen.getByText('$708', { exact: true })).not.toBeInTheDocument()
  await expect.element(screen.getByText('$1908', { exact: true })).not.toBeInTheDocument()
  await intervals.getByRole('radio', { name: 'billing.pricing.monthly' }).click()
  await expect.element(screen.getByText('$59', { exact: true })).toBeInTheDocument()
  await expect.element(screen.getByText('$159', { exact: true })).toBeInTheDocument()
  await expect.element(screen.getByText('$590', { exact: true })).not.toBeInTheDocument()
  await expect.element(screen.getByText('$1590', { exact: true })).not.toBeInTheDocument()
})

it('preserves the chosen monthly interval when education eligibility arrives and refreshes', async () => {
  const request = createDeferred<Awaited<ReturnType<typeof consoleClient.account.education.get>>>()
  fake.console.account.education.get.mockReturnValueOnce(request.promise).mockResolvedValue({
    is_student: true,
    allow_refresh: true,
    can_redeem_discount: true,
    expire_at: null,
    result: true,
  })
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    currentWorkspace: { role: 'owner' },
    features: { education: { enabled: true } },
  })
  onTestFinished(() => queryClient.clear())
  const screen = await render(
    <Providers>
      <Dialog>
        <PricingContent />
      </Dialog>
    </Providers>,
  )
  const annual = screen.getByRole('radio', { name: /billing\.pricing\.annually/ })
  const purchase = screen.getByRole('button', { name: 'billing.plansCommon.upgradeToProfessional' })
  await expect.element(purchase).toHaveAttribute('aria-disabled', 'true')
  await annual.click()
  await screen.getByRole('radio', { name: 'billing.pricing.monthly' }).click()
  request.resolve({
    is_student: true,
    allow_refresh: false,
    can_redeem_discount: true,
    expire_at: null,
    result: true,
  })
  await expect.element(purchase).toBeEnabled()
  await expect.element(annual).not.toBeChecked()
  await expect.element(screen.getByText('$59', { exact: true })).toBeInTheDocument()
  const { consoleQuery } = await import('@/service/console')
  await queryClient.invalidateQueries({ queryKey: consoleQuery.account.education.get.key() })
  await expect.element(annual).not.toBeChecked()
})

it('keeps the purchase button appearance while education eligibility loads', async () => {
  const request = createDeferred<Awaited<ReturnType<typeof consoleClient.account.education.get>>>()
  fake.console.account.education.get.mockReturnValueOnce(request.promise)
  const screen = await setup({ features: { education: { enabled: true } } })
  const purchase = screen.getByRole('button', { name: 'billing.plansCommon.upgradeToProfessional' })
  await expect.element(purchase).toHaveAttribute('aria-disabled', 'true')
  const pendingBackground = getComputedStyle(purchase.element()).backgroundColor
  request.resolve({
    is_student: false,
    allow_refresh: false,
    can_redeem_discount: false,
    expire_at: null,
    result: false,
  })
  await expect.element(purchase).toBeEnabled()
  expect(getComputedStyle(purchase.element()).backgroundColor).toBe(pendingBackground)
})

it('starts cached eligible education accounts on annual pricing with the discount available', async () => {
  const screen = await setup({
    features: { education: { enabled: true } },
    educationStatus: { is_student: true, can_redeem_discount: true },
  })
  await expect
    .element(screen.getByRole('radio', { name: /billing\.pricing\.annually/ }))
    .toBeChecked()
  await expect.element(screen.getByText('$590', { exact: true })).toBeInTheDocument()
  await expect
    .element(screen.getByRole('button', { name: 'education.useEducationDiscount' }))
    .toBeEnabled()
  expect(isBusy(screen.container)).toBe(false)
})

it('keeps prices readable after features fail and restores purchases through Retry', async () => {
  fake.console.features.get
    .mockRejectedValueOnce(
      apiError({ status: 503, code: 'SERVICE_UNAVAILABLE', message: 'Unavailable' }),
    )
    .mockResolvedValue(createFeaturesFixture())
  const screen = await setup()
  await expect.element(screen.getByRole('alert')).toMatchTextContent('common.error')
  await expect
    .element(screen.getByRole('button', { name: 'billing.plansCommon.upgradeToProfessional' }))
    .not.toBeInTheDocument()
  await expect.element(screen.getByText('$59', { exact: true })).toBeInTheDocument()
  await screen.getByRole('button', { name: 'common.operation.retry' }).click()
  await expect
    .element(screen.getByRole('button', { name: 'billing.plansCommon.upgradeToProfessional' }))
    .toBeEnabled()
  await expect.element(screen.getByRole('alert')).not.toBeInTheDocument()
})
