import type {
  GetWorkspacesCurrentSummaryResponse,
  TenantListItemResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import { zLicenseStatus } from '@dify/contracts/api/console/system-features/zod.gen'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { ACCOUNT_SETTING_TAB } from '@/app/components/header/account-setting/constants'
import { consoleQuery } from '@/service/console'
import { createMeteredBalanceFixture } from '@/test/console/current-workspace'
import { createConsoleQueryClient, seedSystemFeaturesLicense } from '@/test/console/query-data'
import { renderWithConsoleQuery as renderWithoutPricingWithoutRouter } from '@/test/console/render'
import { createDeferred } from '@/test/deferred'
import { createRouterTestRenderer } from '@/test/navigation'
import { WorkspaceCard } from '../workspace-card'

const renderWithoutPricing = createRouterTestRenderer(renderWithoutPricingWithoutRouter)

const onPricingUrlUpdate = vi.hoisted(() => vi.fn())

const { mockFetchSummary, mockFetchWorkspaces, mockSwitchWorkspace } = vi.hoisted(() => ({
  mockFetchSummary: vi.fn(),
  mockFetchWorkspaces: vi.fn(),
  mockSwitchWorkspace: vi.fn(),
}))
let workspacePermissionKeys: string[] = []
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.summary.get': mockFetchSummary,
      'workspaces.get': mockFetchWorkspaces,
      'workspaces.switch.post': mockSwitchWorkspace,
    }),
  }
})

const currentWorkspaceValue: GetWorkspacesCurrentSummaryResponse = {
  id: 'workspace-1',
  name: 'Solar Studio',
  plan: 'sandbox',
  role: 'owner',
  credits: 7500,
}
const workspaceMenuAccessibleName = new RegExp(
  `${currentWorkspaceValue.name}.*navigation\\.mainNav\\.workspace\\.openMenu`,
)

let mockCurrentWorkspace: GetWorkspacesCurrentSummaryResponse | undefined = currentWorkspaceValue
let mockWorkspaces: TenantListItemResponse[] = []

const mockCurrentWorkspaceQuery = (
  data: GetWorkspacesCurrentSummaryResponse | undefined = currentWorkspaceValue,
  isPending = false,
) => {
  mockCurrentWorkspace = isPending ? undefined : data
}

type RenderWorkspaceCardOptions = Parameters<typeof renderWithoutPricing>[1] & {
  seedWorkspaces?: boolean
  systemFeaturesLicense?: Parameters<typeof seedSystemFeaturesLicense>[1]
}

const renderWorkspaceCard = (options?: RenderWorkspaceCardOptions) => {
  const { seedWorkspaces = true, systemFeaturesLicense, ...renderOptions } = options ?? {}
  const queryClient = createConsoleQueryClient()
  if (mockCurrentWorkspace)
    queryClient.setQueryData(
      consoleQuery.workspaces.current.summary.get.queryKey(),
      mockCurrentWorkspace,
    )
  if (seedWorkspaces)
    queryClient.setQueryData(consoleQuery.workspaces.get.queryKey(), { workspaces: mockWorkspaces })
  if (systemFeaturesLicense) seedSystemFeaturesLicense(queryClient, systemFeaturesLicense)

  return render(<WorkspaceCard />, {
    ...renderOptions,
    queryClient,
    currentWorkspace: mockCurrentWorkspace ? undefined : null,
    workspacePermissionKeys,
  })
}

const mockWorkspacePermissionKeys = (keys: string[]) => {
  workspacePermissionKeys = keys
}

function render(...args: Parameters<typeof renderWithoutPricing>) {
  args[0] = <NuqsTestingAdapter onUrlUpdate={onPricingUrlUpdate}>{args[0]}</NuqsTestingAdapter>
  return renderWithoutPricing(...args)
}

describe('WorkspaceCard', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockWorkspaces = [
      {
        id: 'workspace-1',
        name: 'Solar Studio',
        plan: 'sandbox',
        status: 'normal',
        created_at: 0,
        current: true,
      },
      {
        id: 'workspace-2',
        name: 'Evan Workspace',
        plan: 'team',
        status: 'normal',
        created_at: 0,
        current: false,
      },
    ]
    mockFetchSummary.mockReturnValue(new Promise(() => {}))
    mockFetchWorkspaces.mockResolvedValue({ workspaces: mockWorkspaces })
    mockSwitchWorkspace.mockReturnValue(new Promise(() => {}))
    mockCurrentWorkspaceQuery()
    mockWorkspacePermissionKeys(['workspace.member.manage'])
  })

  it('keeps full workspace names on the final interactive title owner', async () => {
    const user = userEvent.setup()
    renderWorkspaceCard()

    const trigger = screen.getByRole('button', { name: workspaceMenuAccessibleName })
    expect(trigger).toHaveAttribute('title', 'Solar Studio')
    expect(within(trigger).getByText('Solar Studio')).not.toHaveAttribute('title')

    await user.click(trigger)

    const panel = await screen.findByRole('dialog', { name: 'Solar Studio' })
    const workspaceItem = within(panel).getByRole('button', {
      name: 'Evan Workspace',
    })
    expect(workspaceItem).toHaveAttribute('title', 'Evan Workspace')
    expect(within(workspaceItem).getByText('Evan Workspace')).not.toHaveAttribute('title')
    expect(
      within(panel).getByRole('button', { name: 'navigation.mainNav.workspace.settings' }),
    ).toHaveAttribute('title', 'navigation.mainNav.workspace.settings')
  })

  it('includes the visible workspace plan in the menu trigger accessible name', () => {
    renderWorkspaceCard({ systemFeatures: { deployment_edition: 'CLOUD' } })

    expect(
      screen.getByRole('button', {
        name: /Solar Studio.*sandbox.*navigation\.mainNav\.workspace\.openMenu/i,
      }),
    ).toBeInTheDocument()
  })

  it('hides cloud-only credits and upgrade actions outside cloud edition', () => {
    renderWorkspaceCard()

    expect(screen.getByRole('button', { name: workspaceMenuAccessibleName })).toBeInTheDocument()
    expect(
      screen.queryByRole('link', { name: /navigation\.mainNav\.workspace\.credits/ }),
    ).not.toBeInTheDocument()
    expect(screen.queryByText('billing.upgradeBtn.encourageShort')).not.toBeInTheDocument()
  })

  it('links workspace credits to model provider settings in cloud edition', () => {
    renderWorkspaceCard({ systemFeatures: { deployment_edition: 'CLOUD' } })

    const creditsLink = screen.getByRole('link', {
      name: '7,500 navigation.mainNav.workspace.creditsUnit',
    })

    expect(creditsLink).toHaveAttribute('href', '/integrations/model-provider')
    expect(creditsLink).toHaveTextContent('7,500 navigation.mainNav.workspace.creditsUnit')
  })

  it('links the clamped metered balance to AI Credits Usage and shows the outstanding debt', () => {
    mockCurrentWorkspaceQuery({
      ...currentWorkspaceValue,
      credits: 0,
      metered_balance: createMeteredBalanceFixture({
        signed_balance: '-3019',
        display_signed_balance: '-0.003019',
        debt_amount: '3019',
        display_debt_amount: '0.003019',
        available_for_reserve: '0',
      }),
    })
    renderWorkspaceCard({ systemFeatures: { deployment_edition: 'CLOUD' } })

    const creditsLink = screen.getByRole('link', {
      name: '0 navigation.mainNav.workspace.creditsUnit',
    })
    expect(creditsLink).toHaveAttribute('href', '/integrations/model-provider?view=usage')
    expect(screen.getByText(/billing\.hostedCredits\.debtNotice/)).toBeInTheDocument()
  })

  it('keeps a metered member on the provider list and previews the exact balance', async () => {
    const user = userEvent.setup()
    mockCurrentWorkspaceQuery({
      ...currentWorkspaceValue,
      role: 'normal',
      metered_balance: createMeteredBalanceFixture({ signed_balance: '1987654321' }),
    })
    renderWorkspaceCard({ systemFeatures: { deployment_edition: 'CLOUD' } })
    const link = screen.getByRole('link', {
      name: '1,987.65 navigation.mainNav.workspace.creditsUnit',
    })
    expect(link).toHaveAttribute('href', '/integrations/model-provider')
    await user.hover(link)
    expect(await screen.findByText('1,987.654321')).toBeVisible()
  })

  it('renders unlimited credits from the summary contract', () => {
    mockCurrentWorkspaceQuery({ ...currentWorkspaceValue, credits: -1 })

    renderWorkspaceCard({ systemFeatures: { deployment_edition: 'CLOUD' } })

    expect(screen.getByText('common.license.unlimited')).toBeInTheDocument()
  })

  it('hides the credits link when the summary has no effective credits', () => {
    mockCurrentWorkspaceQuery({ ...currentWorkspaceValue, credits: null })

    renderWorkspaceCard({ systemFeatures: { deployment_edition: 'CLOUD' } })

    expect(
      screen.queryByRole('link', { name: /navigation\.mainNav\.workspace\.credits/ }),
    ).not.toBeInTheDocument()
  })

  it('renders a stable skeleton while the current workspace is loading', () => {
    mockCurrentWorkspaceQuery(undefined, true)

    renderWorkspaceCard()

    expect(
      screen.queryByRole('button', { name: workspaceMenuAccessibleName }),
    ).not.toBeInTheDocument()
    expect(screen.queryByText('Evan Workspace')).not.toBeInTheDocument()
  })

  it('replaces the skeleton once the current workspace cannot be loaded', async () => {
    mockCurrentWorkspaceQuery(undefined, true)
    const summary = createDeferred<GetWorkspacesCurrentSummaryResponse>()
    mockFetchSummary.mockReturnValue(summary.promise)

    const { container } = renderWorkspaceCard()
    expect(container.querySelector('[data-dify-skeleton]')).toBeInTheDocument()

    await act(async () => summary.reject(new Error('Summary unavailable')))

    await waitFor(() =>
      expect(container.querySelector('[data-dify-skeleton]')).not.toBeInTheDocument(),
    )
  })

  it('renders the current workspace before loading the workspace list', async () => {
    const user = userEvent.setup()
    renderWorkspaceCard({ seedWorkspaces: false })

    expect(screen.getByRole('button', { name: workspaceMenuAccessibleName })).toBeInTheDocument()
    expect(screen.getByText('Solar Studio')).toBeInTheDocument()
    expect(mockFetchWorkspaces).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: workspaceMenuAccessibleName }))

    expect(await screen.findByRole('dialog', { name: 'Solar Studio' })).toBeInTheDocument()
    await waitFor(() => expect(mockFetchWorkspaces).toHaveBeenCalledOnce())
    expect(await screen.findByRole('button', { name: 'Evan Workspace' })).toBeInTheDocument()
  })

  it('prefetches the workspace list when the trigger is hovered', async () => {
    const user = userEvent.setup()
    renderWorkspaceCard({ seedWorkspaces: false })

    const trigger = screen.getByRole('button', { name: workspaceMenuAccessibleName })
    await user.hover(trigger)

    await waitFor(() => expect(mockFetchWorkspaces).toHaveBeenCalledOnce())
    expect(screen.queryByRole('dialog', { name: 'Solar Studio' })).not.toBeInTheDocument()

    await user.click(trigger)

    expect(await screen.findByRole('button', { name: 'Evan Workspace' })).toBeInTheDocument()
    expect(mockFetchWorkspaces).toHaveBeenCalledOnce()
  })

  it('prefetches the workspace list when the trigger receives keyboard focus', async () => {
    const user = userEvent.setup()
    renderWorkspaceCard({ seedWorkspaces: false })

    await user.tab()

    expect(screen.getByRole('button', { name: workspaceMenuAccessibleName })).toHaveFocus()
    await waitFor(() => expect(mockFetchWorkspaces).toHaveBeenCalledOnce())
    expect(screen.queryByRole('dialog', { name: 'Solar Studio' })).not.toBeInTheDocument()
  })

  it('keeps workspace controls visible and disabled while the workspace list is loading', async () => {
    const user = userEvent.setup()
    mockFetchWorkspaces.mockReturnValue(new Promise(() => {}))
    renderWorkspaceCard({ seedWorkspaces: false })

    await user.click(screen.getByRole('button', { name: workspaceMenuAccessibleName }))

    const panel = await screen.findByRole('dialog', { name: 'Solar Studio' })
    expect(within(panel).getByText('common.userProfile.workspace')).toBeInTheDocument()
    expect(
      within(panel).getByRole('button', { name: 'navigation.mainNav.workspace.sort.openMenu' }),
    ).toBeDisabled()
    expect(within(panel).getByRole('button', { name: 'common.operation.search' })).toBeDisabled()
    expect(within(panel).getByRole('status', { name: 'common.loading' })).toBeInTheDocument()
    expect(within(panel).queryByRole('button', { name: 'Evan Workspace' })).not.toBeInTheDocument()
  })

  it('uses the current workspace query for billing plan UI', () => {
    mockCurrentWorkspaceQuery({
      ...currentWorkspaceValue,
      plan: 'team',
    })
    renderWorkspaceCard({ systemFeatures: { deployment_edition: 'CLOUD' } })

    expect(screen.getByText('team')).toBeInTheDocument()
    expect(screen.getByText('billing.upgradeBtn.plain')).toBeInTheDocument()
    expect(screen.queryByText(/sandbox/i)).not.toBeInTheDocument()
    expect(screen.queryByText('billing.upgradeBtn.encourageShort')).not.toBeInTheDocument()
  })

  it('shows the Enterprise license status independently of the Cloud billing state', () => {
    mockCurrentWorkspaceQuery({
      ...currentWorkspaceValue,
      plan: null,
    })
    renderWorkspaceCard({
      systemFeatures: {
        deployment_edition: 'ENTERPRISE',
      },
      systemFeaturesLicense: {
        status: zLicenseStatus.enum.active,
      },
    })

    expect(screen.getByText('Enterprise')).toBeInTheDocument()
    expect(screen.queryByText(/sandbox/i)).not.toBeInTheDocument()
  })

  it('filters workspace switcher options from the search action', async () => {
    const user = userEvent.setup()
    renderWorkspaceCard()

    await user.click(screen.getByRole('button', { name: workspaceMenuAccessibleName }))
    const searchTrigger = await screen.findByRole('button', { name: 'common.operation.search' })
    expect(searchTrigger).toHaveAttribute('aria-expanded', 'false')

    await user.click(searchTrigger)

    expect(screen.getByText('common.userProfile.workspace')).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'navigation.mainNav.workspace.sort.openMenu' }),
    ).toBeInTheDocument()
    expect(searchTrigger).toHaveAttribute('aria-expanded', 'true')
    const controlledPanelId = searchTrigger.getAttribute('aria-controls')
    expect(controlledPanelId).toBeTruthy()

    const searchInput = screen.getByPlaceholderText(
      'navigation.mainNav.workspace.searchPlaceholder',
    )
    expect(document.getElementById(controlledPanelId!)).toContainElement(searchInput)
    expect(searchInput).toHaveFocus()
    await user.type(searchInput, 'evan')

    const panel = screen.getByRole('dialog', { name: 'Solar Studio' })
    expect(within(panel).getByRole('button', { name: 'Evan Workspace' })).toBeInTheDocument()
    expect(within(panel).queryByRole('button', { name: 'Solar Studio' })).not.toBeInTheDocument()
  })

  it('announces an empty workspace search result', async () => {
    const user = userEvent.setup()
    renderWorkspaceCard()

    await user.click(screen.getByRole('button', { name: workspaceMenuAccessibleName }))
    await user.click(await screen.findByRole('button', { name: 'common.operation.search' }))
    await user.type(
      screen.getByPlaceholderText('navigation.mainNav.workspace.searchPlaceholder'),
      'missing',
    )

    const panel = screen.getByRole('dialog', { name: 'Solar Studio' })
    expect(within(panel).getByRole('status')).toHaveTextContent(
      'navigation.mainNav.workspace.noResults',
    )
    expect(
      within(panel).queryByRole('list', { name: 'common.userProfile.workspace' }),
    ).not.toBeInTheDocument()
  })

  it('exposes only the current workspace as current', async () => {
    const user = userEvent.setup()
    renderWorkspaceCard()

    await user.click(screen.getByRole('button', { name: workspaceMenuAccessibleName }))

    const panel = await screen.findByRole('dialog', { name: 'Solar Studio' })
    const workspaceList = within(panel).getByRole('list', {
      name: 'common.userProfile.workspace',
    })
    expect(
      within(workspaceList).getByRole('button', { name: 'Solar Studio', current: true }),
    ).toBeInTheDocument()
    expect(
      within(workspaceList).getByRole('button', { name: 'Evan Workspace' }),
    ).not.toHaveAttribute('aria-current')
  })

  it('sorts workspaces by last opened and can sort by created time', async () => {
    const user = userEvent.setup()
    mockWorkspaces = [
      {
        id: 'workspace-1',
        name: 'Solar Studio',
        plan: 'sandbox',
        status: 'normal',
        created_at: 1,
        last_opened_at: 20,
        current: true,
      },
      {
        id: 'workspace-2',
        name: 'Evan Workspace',
        plan: 'team',
        status: 'normal',
        created_at: 3,
        last_opened_at: null,
        current: false,
      },
      {
        id: 'workspace-3',
        name: 'Atlas Workspace',
        plan: 'team',
        status: 'normal',
        created_at: 2,
        last_opened_at: 30,
        current: false,
      },
    ]
    renderWorkspaceCard()

    await user.click(screen.getByRole('button', { name: workspaceMenuAccessibleName }))

    const panel = await screen.findByRole('dialog', { name: 'Solar Studio' })
    const workspaceList = within(panel).getByRole('list', {
      name: 'common.userProfile.workspace',
    })
    const defaultWorkspaceOptions = within(workspaceList)
      .getAllByRole('button')
      .map((item) => item.getAttribute('title'))

    expect(defaultWorkspaceOptions).toEqual(['Atlas Workspace', 'Solar Studio', 'Evan Workspace'])

    const sortTrigger = screen.getByRole('button', {
      name: 'navigation.mainNav.workspace.sort.openMenu',
    })
    expect(sortTrigger).not.toHaveAttribute('data-popup-open')

    await user.click(sortTrigger)

    expect(sortTrigger).toHaveAttribute('data-popup-open', '')

    expect(
      await screen.findByRole('menuitemradio', {
        name: 'navigation.mainNav.workspace.sort.lastOpened',
      }),
    ).toBeInTheDocument()
    await user.click(
      screen.getByRole('menuitemradio', { name: 'navigation.mainNav.workspace.sort.createdTime' }),
    )

    const createdTimeWorkspaceOptions = within(workspaceList)
      .getAllByRole('button')
      .map((item) => item.getAttribute('title'))

    expect(createdTimeWorkspaceOptions).toEqual([
      'Evan Workspace',
      'Atlas Workspace',
      'Solar Studio',
    ])
  })

  it('closes the nested sort menu before the workspace popover on Escape', async () => {
    const user = userEvent.setup()
    renderWorkspaceCard()

    const workspaceTrigger = screen.getByRole('button', { name: workspaceMenuAccessibleName })
    await user.click(workspaceTrigger)
    const panel = await screen.findByRole('dialog', { name: 'Solar Studio' })
    const sortTrigger = within(panel).getByRole('button', {
      name: 'navigation.mainNav.workspace.sort.openMenu',
    })
    await user.click(sortTrigger)
    expect(
      await screen.findByRole('menuitemradio', {
        name: 'navigation.mainNav.workspace.sort.lastOpened',
      }),
    ).toBeInTheDocument()

    await user.keyboard('{Escape}')

    expect(
      screen.queryByRole('menuitemradio', {
        name: 'navigation.mainNav.workspace.sort.lastOpened',
      }),
    ).not.toBeInTheDocument()
    expect(panel).toBeInTheDocument()
    expect(sortTrigger).toHaveFocus()

    await user.keyboard('{Escape}')

    await waitFor(() => expect(panel).not.toBeInTheDocument())
    expect(workspaceTrigger).toHaveFocus()
  })

  it('opens account settings from workspace menu actions', async () => {
    const user = userEvent.setup()
    renderWorkspaceCard({ systemFeatures: { deployment_edition: 'CLOUD' } })

    await user.click(screen.getByRole('button', { name: workspaceMenuAccessibleName }))
    await user.click(
      await screen.findByRole('button', { name: 'navigation.mainNav.workspace.settings' }),
    )

    await waitFor(() =>
      expect(onPricingUrlUpdate.mock.lastCall?.[0].searchParams.get('settings')).toBe(
        ACCOUNT_SETTING_TAB.BILLING,
      ),
    )
  })

  it('opens members settings from workspace menu when billing is disabled', async () => {
    const user = userEvent.setup()
    mockCurrentWorkspaceQuery({
      ...currentWorkspaceValue,
      plan: null,
    })

    renderWorkspaceCard()

    await user.click(screen.getByRole('button', { name: workspaceMenuAccessibleName }))
    await user.click(
      await screen.findByRole('button', { name: 'navigation.mainNav.workspace.settings' }),
    )

    await waitFor(() =>
      expect(onPricingUrlUpdate.mock.lastCall?.[0].searchParams.get('settings')).toBe(
        ACCOUNT_SETTING_TAB.MEMBERS,
      ),
    )
    expect(
      onPricingUrlUpdate.mock.calls.some(
        ([event]) => event.searchParams.get('settings') === ACCOUNT_SETTING_TAB.BILLING,
      ),
    ).toBe(false)
  })

  it('switches workspace from the workspace switcher item', async () => {
    const user = userEvent.setup()
    renderWorkspaceCard()

    await user.click(screen.getByRole('button', { name: workspaceMenuAccessibleName }))
    await user.click(await screen.findByRole('button', { name: 'Evan Workspace' }))

    await waitFor(() =>
      expect(mockSwitchWorkspace).toHaveBeenCalledWith({ body: { tenant_id: 'workspace-2' } }),
    )
  })

  it('closes the popover without switching when the current workspace is selected', async () => {
    const user = userEvent.setup()
    renderWorkspaceCard()

    await user.click(screen.getByRole('button', { name: workspaceMenuAccessibleName }))
    const panel = await screen.findByRole('dialog', { name: 'Solar Studio' })
    await user.click(within(panel).getByRole('button', { name: 'Solar Studio', current: true }))

    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'Solar Studio' })).not.toBeInTheDocument(),
    )
    expect(mockSwitchWorkspace).not.toHaveBeenCalled()
  })

  it('keeps workspace settings visible for dataset operators without member management permission', async () => {
    const user = userEvent.setup()
    mockCurrentWorkspaceQuery({
      ...currentWorkspaceValue,
      role: 'dataset_operator',
    })
    mockWorkspacePermissionKeys([])

    renderWorkspaceCard()

    await user.click(screen.getByRole('button', { name: workspaceMenuAccessibleName }))

    const panel = await screen.findByRole('dialog', { name: 'Solar Studio' })
    expect(panel).toBeInTheDocument()
    expect(
      within(panel).getByRole('button', { name: 'navigation.mainNav.workspace.settings' }),
    ).toBeInTheDocument()
    expect(
      within(panel).queryByRole('button', { name: 'navigation.mainNav.workspace.inviteMembers' }),
    ).not.toBeInTheDocument()
  })

  it('shows invite members when member management permission is available', async () => {
    const user = userEvent.setup()
    mockCurrentWorkspaceQuery({
      ...currentWorkspaceValue,
      role: 'normal',
    })
    mockWorkspacePermissionKeys(['workspace.member.manage'])

    renderWorkspaceCard()

    await user.click(screen.getByRole('button', { name: workspaceMenuAccessibleName }))

    const panel = await screen.findByRole('dialog', { name: 'Solar Studio' })
    expect(
      within(panel).getByRole('button', { name: 'navigation.mainNav.workspace.settings' }),
    ).toBeInTheDocument()
    expect(
      within(panel).getByRole('button', { name: 'navigation.mainNav.workspace.inviteMembers' }),
    ).toBeInTheDocument()
  })

  it('opens members settings for dataset operators when RBAC is disabled', async () => {
    const user = userEvent.setup()
    mockCurrentWorkspaceQuery({
      ...currentWorkspaceValue,
      role: 'dataset_operator',
    })
    mockWorkspacePermissionKeys([])

    renderWorkspaceCard({ systemFeatures: { deployment_edition: 'CLOUD' } })

    await user.click(screen.getByRole('button', { name: workspaceMenuAccessibleName }))
    await user.click(
      await screen.findByRole('button', { name: 'navigation.mainNav.workspace.settings' }),
    )

    await waitFor(() =>
      expect(onPricingUrlUpdate.mock.lastCall?.[0].searchParams.get('settings')).toBe(
        ACCOUNT_SETTING_TAB.MEMBERS,
      ),
    )
  })

  it('opens members settings under RBAC when billing.view is missing', async () => {
    const user = userEvent.setup()
    mockWorkspacePermissionKeys(['workspace.member.manage'])

    renderWorkspaceCard({ systemFeatures: { deployment_edition: 'CLOUD', rbac_enabled: true } })

    await user.click(screen.getByRole('button', { name: workspaceMenuAccessibleName }))
    await user.click(
      await screen.findByRole('button', { name: 'navigation.mainNav.workspace.settings' }),
    )

    await waitFor(() =>
      expect(onPricingUrlUpdate.mock.lastCall?.[0].searchParams.get('settings')).toBe(
        ACCOUNT_SETTING_TAB.MEMBERS,
      ),
    )
  })

  it('opens billing settings under RBAC when billing.view is granted', async () => {
    const user = userEvent.setup()
    mockCurrentWorkspaceQuery({
      ...currentWorkspaceValue,
      role: 'normal',
    })
    mockWorkspacePermissionKeys(['billing.view'])

    renderWorkspaceCard({ systemFeatures: { deployment_edition: 'CLOUD', rbac_enabled: true } })

    await user.click(screen.getByRole('button', { name: workspaceMenuAccessibleName }))
    await user.click(
      await screen.findByRole('button', { name: 'navigation.mainNav.workspace.settings' }),
    )

    await waitFor(() =>
      expect(onPricingUrlUpdate.mock.lastCall?.[0].searchParams.get('settings')).toBe(
        ACCOUNT_SETTING_TAB.BILLING,
      ),
    )
  })

  it('hides invite members when member management permission is missing', async () => {
    const user = userEvent.setup()
    mockWorkspacePermissionKeys([])

    renderWorkspaceCard()

    await user.click(screen.getByRole('button', { name: workspaceMenuAccessibleName }))

    const panel = await screen.findByRole('dialog', { name: 'Solar Studio' })
    expect(
      within(panel).getByRole('button', { name: 'navigation.mainNav.workspace.settings' }),
    ).toBeInTheDocument()
    expect(
      within(panel).queryByRole('button', { name: 'navigation.mainNav.workspace.inviteMembers' }),
    ).not.toBeInTheDocument()
  })
})
