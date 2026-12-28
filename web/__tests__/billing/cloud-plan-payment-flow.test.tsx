import type { GetBillingSubscriptionData } from '@dify/contracts/api/console/billing/types.gen'
import type { CloudPlan } from '@dify/contracts/api/console/features/types.gen'
import { ORPCError } from '@orpc/client'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ALL_PLANS } from '@/app/components/billing/config'
import { CloudPlanCard } from '@/app/components/billing/pricing/plan-card'
import { PlanFeatureInfotip } from '@/app/components/billing/pricing/plan-card/features'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import { createErrorToastCaches } from '@/app/query-error-toast'
import { createConsoleQueryClient, createConsoleQueryWrapper } from '@/test/console/query-data'
import { render as renderWithoutRouter } from '@/test/console/render'
import { createDeferred } from '@/test/deferred'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'

const navigation = createTestNavigation({ url: '/billing' })
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

const { mockGetSubscription, mockGetInvoices } = vi.hoisted(() => ({
  mockGetSubscription: vi.fn(),
  mockGetInvoices: vi.fn(),
}))
let canManageBilling = true
vi.mock('@/context/workspace-state', async () => {
  const { createWorkspaceStateModuleMock } = await import('@/test/console/state-fixture')
  return createWorkspaceStateModuleMock(() => ({ isCurrentWorkspaceManager: canManageBilling }))
})
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'billing.subscription.get': mockGetSubscription,
      'billing.invoices.get': mockGetInvoices,
    }),
  }
})

const renderPlan = ({
  currentPlan = 'sandbox',
  plan = 'professional',
  billingInterval = 'month',
  rbacEnabled = false,
  workspacePermissionKeys = [],
}: {
  currentPlan?: CloudPlan
  plan?: CloudPlan
  billingInterval?: GetBillingSubscriptionData['query']['interval']
  rbacEnabled?: boolean
  workspacePermissionKeys?: string[]
} = {}) => {
  const { wrapper } = createConsoleQueryWrapper({
    queryClient: createConsoleQueryClient({ caches: createErrorToastCaches() }),
    systemFeatures: { deployment_edition: 'CLOUD', rbac_enabled: rbacEnabled },
    workspacePermissionKeys,
  })
  return render(
    <>
      <AppToaster timeout={0} />
      <PlanFeatureInfotip>
        <CloudPlanCard
          plan={plan}
          billingInterval={billingInterval}
          billing={{
            currentPlan,
            currentBillingInterval: 'month',
            isEducationDiscountEligible: false,
          }}
        />
      </PlanFeatureInfotip>
    </>,
    { wrapper },
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  toast.dismiss()
  canManageBilling = true
  mockGetSubscription.mockReset().mockResolvedValue({ url: 'https://pay.example.com/checkout' })
  mockGetInvoices.mockReset().mockResolvedValue({ url: 'https://pay.example.com/invoices' })
  vi.stubGlobal('location', { href: 'https://app.example.com/billing' })
  vi.spyOn(window, 'open').mockReturnValue(null)
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('Cloud plan payment flow', () => {
  it.each([
    { plan: 'professional', interval: 'month', label: 'upgradeToProfessional' },
    { plan: 'team', interval: 'year', label: 'upgradeToTeam' },
  ] as const)(
    'displays $plan pricing and redirects to its $interval checkout',
    async ({ plan, interval, label }) => {
      const user = userEvent.setup()
      renderPlan({ plan, billingInterval: interval })
      const price = ALL_PLANS[plan].price
      expect(screen.getByText(`$${price * (interval === 'year' ? 10 : 1)}`)).toBeInTheDocument()
      await user.click(screen.getByRole('button', { name: `billing.plansCommon.${label}` }))
      await waitFor(() => expect(window.location.href).toBe('https://pay.example.com/checkout'))
      expect(mockGetSubscription).toHaveBeenCalledExactlyOnceWith({ query: { plan, interval } })
      expect(mockGetInvoices).not.toHaveBeenCalled()
    },
  )

  it('explains a failed checkout and keeps the user on the plan', async () => {
    const user = userEvent.setup()
    const startUrl = window.location.href
    mockGetSubscription.mockRejectedValueOnce(
      new ORPCError('billing_request_in_progress', {
        defined: true,
        status: 429,
        message: 'Backend text',
        data: { code: 'billing_request_in_progress' },
      }),
    )
    renderPlan()
    const button = screen.getByRole('button', { name: 'billing.plansCommon.upgradeToProfessional' })
    await user.click(button)
    expect(
      await screen.findByText('requestErrors.code.billing_request_in_progress'),
    ).toBeInTheDocument()
    expect(screen.queryByText('Backend text')).not.toBeInTheDocument()
    expect(window.location.href).toBe(startUrl)
    expect(button).toBeEnabled()
  })

  it.each([
    ['sandbox', 'sandbox'],
    ['professional', 'sandbox'],
    ['team', 'sandbox'],
    ['team', 'professional'],
  ] as const)('hides the purchase action for %s viewing %s', (currentPlan, plan) => {
    renderPlan({ currentPlan, plan })
    expect(
      screen.queryByRole('button', {
        name: /billing\.plansCommon\.(upgradeToProfessional|upgradeToTeam|manageSubscription)$/,
      }),
    ).not.toBeInTheDocument()
  })

  it('opens the billing portal for the current paid subscription after resolving its URL', async () => {
    const user = userEvent.setup()
    const request = createDeferred<{ url: string }>()
    mockGetInvoices.mockReturnValue(request.promise)
    renderPlan({ currentPlan: 'professional', plan: 'professional' })
    await user.click(screen.getByRole('button', { name: 'billing.plansCommon.manageSubscription' }))
    expect(window.location.href).toBe('https://app.example.com/billing')
    await act(async () => request.resolve({ url: 'https://pay.example.com/invoices' }))
    await waitFor(() => expect(window.location.href).toBe('https://pay.example.com/invoices'))
    expect(window.open).not.toHaveBeenCalled()
    expect(mockGetInvoices).toHaveBeenCalledOnce()
    expect(mockGetSubscription).not.toHaveBeenCalled()
  })

  it('stays on the billing page and reports a portal URL request failure', async () => {
    const user = userEvent.setup()
    mockGetInvoices.mockRejectedValueOnce(
      new ORPCError('billing_unavailable', {
        defined: true,
        status: 503,
        message: 'Backend text',
        data: { code: 'billing_unavailable' },
      }),
    )
    renderPlan({ currentPlan: 'professional', plan: 'professional' })
    await user.click(screen.getByRole('button', { name: 'billing.plansCommon.manageSubscription' }))
    expect(await screen.findByText('requestErrors.code.billing_unavailable')).toBeInTheDocument()
    expect(screen.queryByText('Backend text')).not.toBeInTheDocument()
    expect(window.location.href).toBe('https://app.example.com/billing')
    expect(window.open).not.toHaveBeenCalled()
  })

  it('prevents duplicate subscription requests while checkout is pending', async () => {
    const request = createDeferred<{ url: string }>()
    mockGetSubscription.mockReturnValue(request.promise)
    const user = userEvent.setup()
    renderPlan()
    const button = screen.getByRole('button', { name: 'billing.plansCommon.upgradeToProfessional' })
    await user.click(button)
    await user.click(button)
    expect(mockGetSubscription).toHaveBeenCalledOnce()
    await act(async () => request.resolve({ url: 'https://pay.example.com/checkout' }))
    expect(window.location.href).toBe('https://pay.example.com/checkout')
  })

  it.each([
    { currentPlan: 'sandbox', plan: 'professional', label: 'upgradeToProfessional' },
    { currentPlan: 'professional', plan: 'team', label: 'upgradeToTeam' },
  ] as const)(
    'tells a member without billing permission to contact the owner on $label before any click',
    async ({ currentPlan, plan, label }) => {
      const user = userEvent.setup()
      canManageBilling = false
      renderPlan({ currentPlan, plan })
      const button = screen.getByRole('button', { name: `billing.plansCommon.${label}` })
      expect(button).toHaveAttribute('aria-disabled', 'true')
      expect(button).toHaveAccessibleDescription('billing.buyPermissionDeniedTip')
      await user.click(button)
      expect(mockGetSubscription).not.toHaveBeenCalled()
      expect(mockGetInvoices).not.toHaveBeenCalled()
      expect(window.open).not.toHaveBeenCalled()
    },
  )

  it.each([
    ['sandbox', 'sandbox'],
    ['professional', 'sandbox'],
    ['professional', 'professional'],
    ['team', 'professional'],
    ['team', 'team'],
  ] as const)(
    'shows no action to a member without billing permission for %s viewing %s',
    (currentPlan, plan) => {
      canManageBilling = false
      renderPlan({ currentPlan, plan })
      expect(
        screen.queryByRole('button', {
          name: /billing\.plansCommon\.(upgradeToProfessional|upgradeToTeam|manageSubscription)$/,
        }),
      ).not.toBeInTheDocument()
    },
  )

  it('allows plan upgrades under RBAC with billing.manage regardless of legacy role', async () => {
    const user = userEvent.setup()
    canManageBilling = false
    renderPlan({
      currentPlan: 'sandbox',
      plan: 'professional',
      rbacEnabled: true,
      workspacePermissionKeys: ['billing.manage'],
    })
    await user.click(
      screen.getByRole('button', { name: 'billing.plansCommon.upgradeToProfessional' }),
    )
    await waitFor(() => expect(window.location.href).toBe('https://pay.example.com/checkout'))
    expect(mockGetSubscription).toHaveBeenCalledExactlyOnceWith({
      query: { plan: 'professional', interval: 'month' },
    })
  })

  it('allows portal management under RBAC with billing.subscription.manage regardless of legacy role', async () => {
    const user = userEvent.setup()
    canManageBilling = false
    renderPlan({
      currentPlan: 'professional',
      plan: 'professional',
      rbacEnabled: true,
      workspacePermissionKeys: ['billing.subscription.manage'],
    })
    await user.click(screen.getByRole('button', { name: 'billing.plansCommon.manageSubscription' }))
    await waitFor(() => expect(window.location.href).toBe('https://pay.example.com/invoices'))
    expect(mockGetInvoices).toHaveBeenCalledOnce()
    expect(mockGetSubscription).not.toHaveBeenCalled()
  })

  it('blocks plan upgrades under RBAC when only billing.subscription.manage is granted', async () => {
    const user = userEvent.setup()
    canManageBilling = true
    renderPlan({
      currentPlan: 'sandbox',
      plan: 'professional',
      rbacEnabled: true,
      workspacePermissionKeys: ['billing.subscription.manage'],
    })
    const button = screen.getByRole('button', { name: 'billing.plansCommon.upgradeToProfessional' })
    expect(button).toHaveAttribute('aria-disabled', 'true')
    await user.click(button)
    expect(mockGetSubscription).not.toHaveBeenCalled()
  })
})
