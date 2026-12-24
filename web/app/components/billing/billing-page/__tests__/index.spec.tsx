import { ORPCError } from '@orpc/client'
import { act, screen } from '@testing-library/react'
import { consoleQuery } from '@/service/console'
import { createMeteredBalanceFixture } from '@/test/console/current-workspace'
import { createConsoleQueryClient, createConsoleQueryWrapper } from '@/test/console/query-data'
import { render } from '@/test/console/render'
import Billing from '../index'

let currentBillingUrl: string | undefined = 'https://billing.example.com'
let isManager = true
let deploymentEdition: 'CLOUD' | 'COMMUNITY' = 'CLOUD'
let rbacEnabled = false
let workspacePermissionKeys: string[] = []

const mocks = vi.hoisted(() => ({
  request: vi.fn(() => new Promise(() => {})),
  getInvoices: vi.fn(() => new Promise(() => {})),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'billing.invoices.get': mocks.getInvoices,
    }),
  }
})

vi.mock('@/service/base', () => ({
  request: mocks.request,
}))

vi.mock('../../plan', () => ({
  PlanComp: ({ loc }: { loc: string }) => <div data-testid="plan-component" data-loc={loc} />,
  PlanLoading: () => null,
}))

const renderBilling = () => {
  const queryClient = createConsoleQueryClient()
  if (currentBillingUrl) {
    queryClient.setQueryData(consoleQuery.billing.invoices.get.queryOptions().queryKey, {
      url: currentBillingUrl,
    })
  }
  const { wrapper } = createConsoleQueryWrapper({
    queryClient,
    currentWorkspace: {
      role: isManager ? 'owner' : 'normal',
      metered_balance: createMeteredBalanceFixture(),
    },
    systemFeatures: { deployment_edition: deploymentEdition, rbac_enabled: rbacEnabled },
    workspacePermissionKeys,
  })

  return { ...render(<Billing />, { wrapper }), queryClient }
}

describe('Billing', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    currentBillingUrl = 'https://billing.example.com'
    isManager = true
    deploymentEdition = 'CLOUD'
    rbacEnabled = false
    workspacePermissionKeys = []
  })

  it('keeps the plan and invoices without a metered wallet or usage panel', () => {
    renderBilling()
    expect(screen.getByTestId('plan-component')).toBeVisible()
    expect(screen.getByRole('link', { name: /billing.viewBillingTitle/ })).toBeVisible()
    expect(
      screen.queryByRole('region', { name: 'billing.hostedCredits.title' }),
    ).not.toBeInTheDocument()
    expect(screen.queryByText('billing.hostedCredits.ledger')).not.toBeInTheDocument()
  })

  it('hides the billing action from non-manager members', () => {
    isManager = false

    renderBilling()

    expect(screen.queryByText('billing.viewBillingTitle')).not.toBeInTheDocument()
  })

  it('hides the billing action when billing is disabled', () => {
    deploymentEdition = 'COMMUNITY'

    renderBilling()

    expect(screen.queryByText('billing.viewBillingTitle')).not.toBeInTheDocument()
  })

  it('enables the manager billing link only after its URL becomes available', async () => {
    currentBillingUrl = undefined

    const { queryClient } = renderBilling()

    expect(screen.getByText('billing.viewBillingTitle')).toBeInTheDocument()
    expect(
      screen.queryByRole('link', { name: /billing\.viewBillingTitle/ }),
    ).not.toBeInTheDocument()

    act(() =>
      queryClient.setQueryData(consoleQuery.billing.invoices.get.queryOptions().queryKey, {
        url: 'https://billing.example.com',
      }),
    )
    const link = await screen.findByRole('link', { name: /billing\.viewBillingTitle/ })
    expect(link).toHaveAttribute('href', 'https://billing.example.com')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
  })

  it('explains why the billing link is unavailable', async () => {
    currentBillingUrl = undefined
    mocks.getInvoices.mockRejectedValueOnce(
      new ORPCError('billing_unavailable', { defined: true, status: 503, message: 'Backend text' }),
    )

    renderBilling()

    expect(await screen.findByText('billing.errors.unavailable')).toBeInTheDocument()
    expect(screen.queryByText('billing.viewBillingDescription')).not.toBeInTheDocument()
    expect(
      screen.queryByRole('link', { name: /billing\.viewBillingTitle/ }),
    ).not.toBeInTheDocument()
  })

  it('keeps a working billing link when a background refresh fails', async () => {
    mocks.getInvoices.mockRejectedValueOnce(
      new ORPCError('billing_unavailable', { defined: true, status: 503 }),
    )

    const { queryClient } = renderBilling()
    await act(() =>
      queryClient.refetchQueries({
        queryKey: consoleQuery.billing.invoices.get.queryOptions().queryKey,
      }),
    )

    expect(
      queryClient.getQueryState(consoleQuery.billing.invoices.get.queryOptions().queryKey)?.status,
    ).toBe('error')
    expect(screen.getByRole('link', { name: /billing\.viewBillingTitle/ })).toHaveAttribute(
      'href',
      'https://billing.example.com',
    )
    expect(screen.getByText('billing.viewBillingDescription')).toBeInTheDocument()
    expect(screen.queryByText('billing.errors.unavailable')).not.toBeInTheDocument()
  })

  it('shows the billing portal link under RBAC when billing.subscription.manage is granted', () => {
    isManager = false
    rbacEnabled = true
    workspacePermissionKeys = ['billing.subscription.manage']

    renderBilling()

    expect(screen.getByRole('link', { name: /billing\.viewBillingTitle/ })).toHaveAttribute(
      'href',
      'https://billing.example.com',
    )
  })

  it('hides the billing portal link under RBAC without billing.subscription.manage', () => {
    isManager = true
    rbacEnabled = true
    workspacePermissionKeys = ['billing.manage']

    renderBilling()

    expect(screen.queryByText('billing.viewBillingTitle')).not.toBeInTheDocument()
  })
})
