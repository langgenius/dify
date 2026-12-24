import { act, render as renderWithoutRouter, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createRouterTestRenderer } from '@/test/navigation'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { PlanComp } from '../index'

const render = createRouterTestRenderer(renderWithoutRouter)

const getSubscription = vi.hoisted(() => vi.fn())

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'billing.subscription.get': getSubscription,
    }),
  }
})

vi.mock('@/app/components/billing/usage-info', () => ({
  UsageInfo: () => null,
}))

vi.mock('@/app/components/billing/usage-info/vector-space-info', () => ({
  VectorSpaceInfo: () => null,
}))

vi.mock('../assets/professional', () => ({
  default: () => null,
}))

vi.mock('../assets/sandbox', () => ({
  default: () => null,
}))

vi.mock('../assets/team', () => ({
  default: () => null,
}))

const renderPlan = (
  educationStatus = { allow_refresh: false, is_student: false, can_redeem_discount: false },
  role: 'normal' | 'owner' = 'normal',
  {
    rbacEnabled = false,
    workspacePermissionKeys = [],
  }: { rbacEnabled?: boolean; workspacePermissionKeys?: string[] } = {},
) => {
  const { queryClient, wrapper } = createConsoleQueryWrapper({
    educationStatus,
    currentWorkspace: { role },
    features: {
      education: { enabled: true },
      billing: { subscription: { plan: 'sandbox' } },
    },
    systemFeatures: { deployment_edition: 'CLOUD', rbac_enabled: rbacEnabled },
    workspacePermissionKeys,
  })
  queryClient.setQueryData(consoleQuery.features.vectorSpace.get.queryKey(), {
    size: 0,
    limit: 50,
    usage_unknown: false,
  })

  const { wrapper: UrlState } = createNuqsTestWrapper()
  return render(
    <UrlState>
      <PlanComp loc="billing-page" />
    </UrlState>,
    { wrapper },
  )
}

beforeEach(() => getSubscription.mockReset())
afterEach(() => vi.restoreAllMocks())

describe('PlanComp education actions', () => {
  it('links eligible accounts to education verification', () => {
    renderPlan()

    const educationLink = screen.getByRole('link', { name: 'education.toVerified' })
    expect(educationLink).toHaveAttribute('href', '/education/verify')
  })

  it('hides education verification for a verified account that is not expiring', () => {
    renderPlan({ allow_refresh: false, is_student: true, can_redeem_discount: false })

    expect(screen.queryByRole('link', { name: 'education.toVerified' })).not.toBeInTheDocument()
  })

  it('starts yearly education checkout for a verified Sandbox owner and stays busy while redirecting', async () => {
    const user = userEvent.setup()
    const checkoutUrl = 'https://checkout.example.com/education'
    const navigate = vi.spyOn(window.location, 'href', 'set').mockImplementation(() => {})
    let finishRequest = () => {}
    const pendingRequest = new Promise<void>((resolve) => {
      finishRequest = resolve
    })
    getSubscription.mockImplementation(async () => {
      await pendingRequest
      return { url: checkoutUrl }
    })
    renderPlan({ allow_refresh: false, is_student: true, can_redeem_discount: true }, 'owner')

    const discountButton = screen.getByRole('button', { name: 'education.useEducationDiscount' })
    await user.click(discountButton)

    expect(getSubscription).toHaveBeenCalledWith({
      query: { plan: 'professional', interval: 'year' },
    })
    expect(discountButton).toBeDisabled()
    await user.click(discountButton)
    expect(getSubscription).toHaveBeenCalledTimes(1)

    await act(async () => {
      finishRequest()
      await pendingRequest
    })

    expect(navigate).toHaveBeenCalledWith(checkoutUrl)
    expect(discountButton).toBeDisabled()
    await user.click(discountButton)
    expect(getSubscription).toHaveBeenCalledTimes(1)
  })

  it('hides the education discount once this verification period has used it', () => {
    renderPlan({ allow_refresh: false, is_student: true, can_redeem_discount: false }, 'owner')

    expect(
      screen.queryByRole('button', { name: 'education.useEducationDiscount' }),
    ).not.toBeInTheDocument()
  })

  it('shows the education discount under RBAC when billing.manage is granted regardless of legacy role', () => {
    renderPlan({ allow_refresh: false, is_student: true, can_redeem_discount: true }, 'normal', {
      rbacEnabled: true,
      workspacePermissionKeys: ['billing.manage'],
    })

    expect(
      screen.getByRole('button', { name: 'education.useEducationDiscount' }),
    ).toBeInTheDocument()
  })

  it('hides the education discount under RBAC without billing.manage', () => {
    renderPlan({ allow_refresh: false, is_student: true, can_redeem_discount: true }, 'owner', {
      rbacEnabled: true,
      workspacePermissionKeys: ['billing.subscription.manage'],
    })

    expect(
      screen.queryByRole('button', { name: 'education.useEducationDiscount' }),
    ).not.toBeInTheDocument()
  })
})
