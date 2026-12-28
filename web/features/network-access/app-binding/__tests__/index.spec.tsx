import type {
  AppNetworkAccessGroupBindingResponse,
  AppNetworkAccessGroupResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { CloudPlan } from '@dify/contracts/api/console/features/types.gen'
import type {
  GetWorkspacesCurrentSummaryResponse,
  NetworkAccessGroupResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { ReactNode } from 'react'
import { act, configure, getConfig, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createInstance } from 'i18next'
import { initReactI18next } from 'react-i18next'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import { toast } from '@/app/notifications'
import { createErrorToastCaches } from '@/app/query-error-toast'
import appOverviewTranslations from '@/i18n/locales/en-US/app-overview.json'
import commonTranslations from '@/i18n/locales/en-US/common.json'
import deploymentTranslations from '@/i18n/locales/en-US/deployments.json'
import navigationTranslations from '@/i18n/locales/en-US/navigation.json'
import toolsTranslations from '@/i18n/locales/en-US/tools.json'
import { consoleQuery } from '@/service/console'
import { TEST_NETWORK_ACCESS_GROUP_ID, TEST_WORKSPACE_ID } from '@/test/console/ids'
import {
  createNetworkAccessGroupFixture,
  seedAppNetworkAccessGroup,
  seedNetworkAccessGroups,
} from '@/test/console/network-access'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery } from '@/test/console/render'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { AccessControlEntry } from '..'

vi.mock('@/app/components/base/amplitude/utils', () => ({ trackEvent: vi.fn() }))
vi.unmock('react-i18next')

const initialSearchParams = 'source=network-access'

const renderEntry = ({
  plan,
  deploymentEdition = 'CLOUD',
  groups = [],
  binding = null,
  availableAccessPoints = ['webapp', 'service_api', 'mcp'],
  role = 'owner',
  canEditBinding = true,
  isPublished = false,
}: {
  plan?: CloudPlan
  deploymentEdition?: 'CLOUD' | 'COMMUNITY' | 'ENTERPRISE'
  groups?: NetworkAccessGroupResponse[]
  binding?: AppNetworkAccessGroupBindingResponse | null
  availableAccessPoints?: AppNetworkAccessGroupResponse['available_access_points']
  role?: GetWorkspacesCurrentSummaryResponse['role']
  canEditBinding?: boolean
  isPublished?: boolean
} = {}) => {
  const queryClient = createConsoleQueryClient()
  const entitled = plan === 'professional' || plan === 'team'
  seedNetworkAccessGroups(queryClient, { entitled, groups })
  seedAppNetworkAccessGroup(queryClient, 'app-1', {
    entitled,
    binding,
    available_access_points: availableAccessPoints,
  })
  // Keep nuqs' real parsers and assert the complete resulting query, including retained params.
  const { wrapper: UrlState, onUrlUpdate } = createNuqsTestWrapper({
    searchParams: initialSearchParams,
    hasMemory: true,
  })
  const rendered = renderWithConsoleQuery(
    <UrlState>
      <AccessControlEntry
        appMode="chat"
        appId="app-1"
        appIcon={null}
        isPublished={isPublished}
        canEditBinding={canEditBinding}
      />
    </UrlState>,
    {
      queryClient,
      currentWorkspace: { role },
      systemFeatures: { deployment_edition: deploymentEdition },
      features: plan
        ? {
            billing: {
              subscription: { interval: 'month', plan },
            },
          }
        : undefined,
    },
  )
  const getSearchParams = () =>
    onUrlUpdate.mock.lastCall?.[0].searchParams ?? new URLSearchParams(initialSearchParams)
  return {
    ...rendered,
    getSearchParams,
    onUrlUpdate,
    rerender: (ui: ReactNode) => rendered.rerender(<UrlState>{ui}</UrlState>),
  }
}

const metadataResponse = (request: Request) => {
  if (request.url.endsWith('/check-current-ip'))
    return Response.json({ allowed: true, client_ip: '203.0.113.42', policy_version: 1 })
  if (request.url.endsWith('/network-access-groups/current-ip'))
    return Response.json({ client_ip: '203.0.113.42' })
}

beforeEach(async () => {
  await createInstance()
    .use(initReactI18next)
    .init({
      lng: 'en-US',
      fallbackLng: 'en-US',
      keySeparator: false,
      interpolation: { escapeValue: false },
      resources: {
        'en-US': {
          appOverview: appOverviewTranslations,
          common: commonTranslations,
          deployments: deploymentTranslations,
          navigation: navigationTranslations,
          tools: toolsTranslations,
        },
      },
    })
  const fallback = vi.mocked(globalThis.fetch).getMockImplementation()!
  vi.mocked(globalThis.fetch).mockImplementation(
    async (input, init) => metadataResponse(new Request(input, init)) ?? fallback(input, init),
  )
})

const getChip = () => screen.getByRole('button', { name: /Access Control/ })

const hoverForTooltip = async (
  target: HTMLElement,
  assertTooltip: () => void,
  { unhover = false } = {},
) => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  const originalAsyncWrapper = getConfig().asyncWrapper
  // RTL's asyncWrapper drains a timer it only advances through Jest globals.
  configure({ asyncWrapper: (callback) => callback() })
  const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTimeAsync })
  try {
    await act(async () => {
      await user.hover(target)
    })
    await act(() => vi.advanceTimersByTimeAsync(600))
    assertTooltip()
    if (unhover) {
      await act(async () => {
        await user.unhover(target)
      })
    }
  } finally {
    configure({ asyncWrapper: originalAsyncWrapper })
    vi.useRealTimers()
  }
}

const createBinding = (
  overrides: Partial<AppNetworkAccessGroupBindingResponse> = {},
): AppNetworkAccessGroupBindingResponse => ({
  id: 'binding-1',
  tenant_id: TEST_WORKSPACE_ID,
  app_id: 'app-1',
  enabled: true,
  group_id: TEST_NETWORK_ACCESS_GROUP_ID,
  access_points: ['webapp', 'service_api', 'mcp'],
  version: 2,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
  ...overrides,
})

describe('AccessControlEntry', () => {
  it.each([
    { entryStatus: 'off', plan: 'professional', binding: null },
    { entryStatus: 'paused', plan: 'professional', binding: createBinding({ enabled: false }) },
    { entryStatus: 'on', plan: 'professional', binding: createBinding() },
    {
      entryStatus: 'partial',
      plan: 'professional',
      binding: createBinding({ access_points: ['webapp'] }),
    },
    { entryStatus: 'sandbox', plan: 'sandbox', binding: null },
    { entryStatus: 'lapsed', plan: 'sandbox', binding: createBinding() },
  ] as const)(
    'reports the $entryStatus status before opening the panel',
    async ({ entryStatus, plan, binding }) => {
      const user = userEvent.setup()
      renderEntry({ plan, binding, groups: [createNetworkAccessGroupFixture()] })
      await user.click(getChip())
      expect(
        vi
          .mocked(trackEvent)
          .mock.calls.filter(([event]) => event === 'access_control_entry_click'),
      ).toEqual([
        [
          'access_control_entry_click',
          {
            app_id: 'app-1',
            app_mode: 'chat',
            access_point_total: 3,
            entry_status: entryStatus,
            has_draft: false,
          },
        ],
      ])
    },
  )

  it('tracks an upgrade click when turning on a lapsed binding', async () => {
    const user = userEvent.setup()
    renderEntry({
      plan: 'sandbox',
      binding: createBinding(),
      groups: [createNetworkAccessGroupFixture()],
    })
    await user.click(getChip())
    await user.click(screen.getByRole('button', { name: /Turn on/ }))
    expect(trackEvent).toHaveBeenCalledWith('access_control_upgrade_click', {
      app_id: 'app-1',
      app_mode: 'chat',
      access_point_total: 3,
      plan_state: 'lapsed',
    })
  })

  it('reflects effective enforcement through entitlement loss, upgrade, and manual pause', async () => {
    const user = userEvent.setup()
    const binding = createBinding()
    const { queryClient } = renderEntry({
      plan: 'professional',
      groups: [createNetworkAccessGroupFixture()],
      binding,
    })
    expect(getChip()).toHaveTextContent('ON')

    await act(async () => {
      seedAppNetworkAccessGroup(queryClient, 'app-1', {
        entitled: false,
        effective_enabled: false,
        binding,
      })
    })
    await waitFor(() => expect(getChip()).toHaveTextContent('PRO'))

    // Restoring entitlement does not resume a suspended binding automatically.
    await act(async () => {
      seedAppNetworkAccessGroup(queryClient, 'app-1', {
        entitled: true,
        effective_enabled: false,
        binding,
      })
    })
    await waitFor(() => expect(getChip()).toHaveTextContent('Pause'))
    await user.click(getChip())
    expect(screen.getByRole('switch', { name: 'Restrict by IP address' })).not.toBeChecked()
    expect(screen.queryByText('Restricted to Internal Network')).not.toBeInTheDocument()

    await act(async () => {
      seedAppNetworkAccessGroup(queryClient, 'app-1', {
        effective_enabled: true,
        binding: { ...binding, version: 3 },
      })
    })
    await waitFor(() => expect(getChip()).toHaveTextContent('ON'))
    expect(screen.getByRole('switch', { name: 'Restrict by IP address' })).toBeChecked()

    await act(async () => {
      seedAppNetworkAccessGroup(queryClient, 'app-1', {
        effective_enabled: false,
        binding: { ...binding, enabled: false, version: 4 },
      })
    })
    await waitFor(() => expect(getChip()).toHaveTextContent('Pause'))
    expect(screen.getByRole('switch', { name: 'Restrict by IP address' })).not.toBeChecked()
  })

  it('tracks first configuration, dismissal and draft restoration without duplicating entry clicks', async () => {
    const user = userEvent.setup()
    renderEntry({ plan: 'professional', groups: [createNetworkAccessGroupFixture()] })
    await user.click(getChip())
    expect(trackEvent).toHaveBeenCalledWith('access_control_entry_click', {
      app_id: 'app-1',
      app_mode: 'chat',
      access_point_total: 3,
      entry_status: 'off',
      has_draft: false,
    })
    expect(trackEvent).toHaveBeenCalledWith('access_control_interaction', {
      app_id: 'app-1',
      app_mode: 'chat',
      access_point_total: 3,
      action: 'edit_started',
      edit_entry: 'first_config',
    })
    await user.click(screen.getByRole('button', { name: /Internal Network/ }))
    expect(trackEvent).toHaveBeenCalledWith('access_control_interaction', {
      app_id: 'app-1',
      app_mode: 'chat',
      access_point_total: 3,
      action: 'policy_selected',
      policy_id: TEST_NETWORK_ACCESS_GROUP_ID,
    })
    await user.keyboard('{Escape}')
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument(),
    )
    expect(trackEvent).toHaveBeenCalledWith('access_control_interaction', {
      app_id: 'app-1',
      app_mode: 'chat',
      access_point_total: 3,
      action: 'edit_abandoned',
      abandon_method: 'dismiss',
    })
    await user.click(getChip())
    expect(trackEvent).toHaveBeenLastCalledWith('access_control_interaction', {
      app_id: 'app-1',
      app_mode: 'chat',
      access_point_total: 3,
      action: 'edit_started',
      edit_entry: 'draft_restored',
    })
    expect(
      vi.mocked(trackEvent).mock.calls.filter(([event]) => event === 'access_control_entry_click'),
    ).toHaveLength(2)
  })

  it('reports a binding that fails to load instead of hiding the entry silently', async () => {
    const errorToast = vi.spyOn(toast, 'error')
    const queryClient = createConsoleQueryClient({ caches: createErrorToastCaches() })
    seedNetworkAccessGroups(queryClient, { entitled: true, groups: [] })
    const fallback = vi.mocked(globalThis.fetch).getMockImplementation()!
    vi.mocked(globalThis.fetch).mockImplementation(async (input, init) => {
      const request = new Request(input, init)
      if (new URL(request.url).pathname.endsWith('/apps/app-1/network-access-group'))
        return Response.json({ message: 'Access control unavailable' }, { status: 503 })
      return fallback(input, init)
    })
    const { wrapper: UrlState } = createNuqsTestWrapper({ searchParams: initialSearchParams })
    renderWithConsoleQuery(
      <UrlState>
        <AccessControlEntry
          appMode="chat"
          appId="app-1"
          appIcon={null}
          isPublished={false}
          canEditBinding
        />
      </UrlState>,
      {
        queryClient,
        currentWorkspace: { role: 'owner' },
        systemFeatures: { deployment_edition: 'CLOUD' },
        features: { billing: { subscription: { interval: 'month', plan: 'professional' } } },
      },
    )

    await waitFor(() =>
      expect(errorToast).toHaveBeenCalledExactlyOnceWith('Access control unavailable'),
    )
    expect(screen.queryByRole('button', { name: /Access Control/ })).not.toBeInTheDocument()
  })

  it('does not render on community edition', () => {
    renderEntry({ deploymentEdition: 'COMMUNITY', plan: 'sandbox' })

    expect(screen.queryByRole('button', { name: /Access Control/ })).not.toBeInTheDocument()
    expect(trackEvent).not.toHaveBeenCalled()
  })

  it('does not render on enterprise edition', () => {
    renderEntry({ deploymentEdition: 'ENTERPRISE', plan: 'sandbox' })

    expect(screen.queryByRole('button', { name: /Access Control/ })).not.toBeInTheDocument()
  })

  it.each([
    { enabled: true, accessPoints: ['webapp', 'service_api', 'mcp'], coverage: '3 of 3' },
    { enabled: true, accessPoints: ['webapp'], coverage: '1 of 3' },
    { enabled: false, accessPoints: ['webapp', 'service_api', 'mcp'], coverage: '3 of 3' },
  ] as const)(
    'shows PRO and the saved resume configuration on Cloud sandbox (%j)',
    async ({ enabled, accessPoints, coverage }) => {
      const user = userEvent.setup()
      const { getSearchParams } = renderEntry({
        plan: 'sandbox',
        groups: [createNetworkAccessGroupFixture()],
        binding: {
          id: 'binding-1',
          tenant_id: TEST_WORKSPACE_ID,
          app_id: 'app-1',
          enabled,
          group_id: TEST_NETWORK_ACCESS_GROUP_ID,
          access_points: [...accessPoints],
          version: 2,
          created_at: '2026-01-01T00:00:00Z',
          updated_at: '2026-01-01T00:00:00Z',
        },
      })

      expect(within(getChip()).getByText('PRO')).toBeInTheDocument()
      await hoverForTooltip(
        getChip(),
        () => {
          expect(
            screen.getByText('No longer protected — available on Professional and Team plans'),
          ).toBeInTheDocument()
        },
        { unhover: true },
      )
      await user.click(getChip())
      expect(screen.getByText('This app is no longer protected')).toBeInTheDocument()
      expect(
        screen.getByText('Access control is available on Professional and Team plans.'),
      ).toBeInTheDocument()
      expect(screen.getByText('Ready to resume')).toBeInTheDocument()
      expect(screen.getByText('Internal Network')).toBeInTheDocument()
      expect(screen.getByText(`Protects ${coverage} access points`)).toBeInTheDocument()
      expect(screen.queryByText('Restricted to Internal Network')).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument()
      expect(
        screen.queryByRole('switch', { name: 'Restrict by IP address' }),
      ).not.toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: 'Turn on Access Control' }))
      expect(getSearchParams().toString()).toBe('source=network-access&pricing=open')
    },
  )

  it('shows the plan requirement for an unconfigured Cloud sandbox app', async () => {
    renderEntry({ plan: 'sandbox' })

    const chip = getChip()
    expect(chip).toBeInTheDocument()
    expect(within(chip).getByText('PRO')).toBeInTheDocument()
    expect(within(chip).queryByRole('button')).not.toBeInTheDocument()
    await hoverForTooltip(chip, () => {
      expect(screen.getByText('Available on Professional and Team plans')).toBeInTheDocument()
      expect(screen.queryByText(/No longer protected/)).not.toBeInTheDocument()
    })
  })

  it.each([
    {
      accessPoints: ['webapp', 'service_api', 'mcp'],
      tooltip: '3 of 4 access points are protected',
    },
    {
      accessPoints: ['webapp', 'service_api', 'mcp', 'trigger'],
      tooltip: 'All 4 access points are protected',
    },
  ] as const)('shows "$tooltip" on hover', async ({ accessPoints, tooltip }) => {
    renderEntry({
      plan: 'professional',
      groups: [createNetworkAccessGroupFixture()],
      binding: createBinding({ access_points: [...accessPoints] }),
      availableAccessPoints: ['webapp', 'service_api', 'mcp', 'trigger'],
    })

    await hoverForTooltip(getChip(), () => {
      expect(screen.getByText(tooltip)).toBeInTheDocument()
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    })
  })

  it.each(['professional', 'team'] as const)(
    'renders the unpaid-config Off chip on Cloud %s',
    (plan) => {
      renderEntry({ plan })

      const chip = getChip()
      expect(chip).toBeInTheDocument()
      expect(within(chip).getByText('Off')).toBeInTheDocument()
      expect(within(chip).queryByText('PRO')).not.toBeInTheDocument()
    },
  )

  it('opens the paywall popover from the chip and sends the user to pricing', async () => {
    const user = userEvent.setup()
    const { getSearchParams } = renderEntry({ plan: 'sandbox' })

    await user.click(getChip())

    expect(
      screen.getByRole('dialog', { name: 'Restrict this app to IP addresses you trust' }),
    ).toHaveAccessibleDescription(
      'Only requests from the IP policies you choose can reach this app’s access points. Available on Professional and Team plans.',
    )
    expect(
      screen.getByText("This app is only available on your organization's network."),
    ).toBeInTheDocument()
    expect(screen.getAllByText('PRO')).toHaveLength(2)

    const turnOn = screen.getByRole('button', { name: 'Turn on Access Control' })
    expect(turnOn).not.toHaveTextContent('PRO')
    await user.click(turnOn)

    expect(getSearchParams().toString()).toBe('source=network-access&pricing=open')
    expect(trackEvent).toHaveBeenLastCalledWith('access_control_upgrade_click', {
      app_id: 'app-1',
      app_mode: 'chat',
      access_point_total: 3,
      plan_state: 'sandbox',
    })
  })

  it('closes the paywall on Escape without side effects', async () => {
    const user = userEvent.setup()
    const { getSearchParams } = renderEntry({ plan: 'sandbox' })

    await user.click(getChip())
    expect(screen.getByText('Restrict this app to IP addresses you trust')).toBeInTheDocument()

    await user.keyboard('{Escape}')

    await waitFor(() => {
      expect(
        screen.queryByText('Restrict this app to IP addresses you trust'),
      ).not.toBeInTheDocument()
    })
    expect(getSearchParams().toString()).toBe(initialSearchParams)
  })

  it('opens the first-time config popover for paid workspaces without a back control', async () => {
    const user = userEvent.setup()
    renderEntry({ plan: 'professional' })

    await user.click(getChip())

    expect(screen.getByText('No IP policies in this workspace yet')).toBeInTheDocument()
    expect(screen.getByText('A policy is the list of IP addresses allowed in.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Back' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled()
    expect(screen.getByRole('switch', { name: 'Web App' })).toHaveAttribute('aria-disabled', 'true')
    expect(screen.getByRole('switch', { name: 'Backend Service API' })).toHaveAttribute(
      'aria-disabled',
      'true',
    )
    expect(screen.getByRole('switch', { name: 'MCP Server' })).toHaveAttribute(
      'aria-disabled',
      'true',
    )
    expect(screen.queryByRole('switch', { name: 'Trigger' })).not.toBeInTheDocument()
    expect(screen.queryByText('Not protected')).not.toBeInTheDocument()
  })

  it('opens the new policy dialog from the empty-state create action', async () => {
    const user = userEvent.setup()
    const { getSearchParams } = renderEntry({ plan: 'professional' })

    await user.click(getChip())
    await user.click(screen.getByRole('button', { name: 'Create an IP policy' }))

    expect(screen.getByRole('heading', { name: 'New IP Policy' })).toBeInTheDocument()
    expect(getSearchParams().toString()).toBe(initialSearchParams)
  })

  it('returns to the empty-state config after canceling the new policy dialog', async () => {
    const user = userEvent.setup()
    const { getSearchParams } = renderEntry({ plan: 'professional' })

    await user.click(getChip())
    await user.click(screen.getByRole('button', { name: 'Create an IP policy' }))
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancel' }))

    await waitFor(() => {
      expect(screen.queryByRole('heading', { name: 'New IP Policy' })).not.toBeInTheDocument()
    })
    expect(screen.getByText('No IP policies in this workspace yet')).toBeInTheDocument()
    expect(getSearchParams().toString()).toBe(initialSearchParams)
  })

  it('posts a new policy from the empty-state dialog without opening Settings', async () => {
    const user = userEvent.setup()
    const created = createNetworkAccessGroupFixture({
      id: 'group-office',
      name: 'Office',
      allowed_cidrs: ['10.0.0.0/8'],
    })
    const posted: Array<{ method: string; url: string; body: unknown }> = []
    vi.mocked(globalThis.fetch).mockImplementation(async (input, init) => {
      const request = input instanceof Request ? input : new Request(String(input), init)
      const metadata = metadataResponse(request)
      if (metadata) return metadata
      const bodyText =
        request.method === 'GET' || request.method === 'HEAD' ? '' : await request.text()
      posted.push({
        method: request.method,
        url: request.url,
        body: bodyText ? JSON.parse(bodyText) : null,
      })
      if (request.method === 'GET') {
        return request.url.endsWith('/network-access-groups')
          ? Response.json({ tenant_id: TEST_WORKSPACE_ID, entitled: true, groups: [created] })
          : Response.json({
              tenant_id: TEST_WORKSPACE_ID,
              app_id: 'app-1',
              entitled: true,
              binding: null,
              available_access_points: ['webapp', 'service_api', 'mcp'],
              effective_enabled: false,
            })
      }
      return Response.json({ group: created }, { status: 201 })
    })
    const { getSearchParams } = renderEntry({ plan: 'professional' })

    await user.click(getChip())
    await user.click(screen.getByRole('button', { name: 'Create an IP policy' }))
    await user.type(screen.getByPlaceholderText('e.g. Internal Network'), 'Office')
    await user.type(screen.getByPlaceholderText('10.0.0.0/8'), '10.0.0.0/8')
    await user.click(screen.getByRole('button', { name: 'Create' }))

    await waitFor(() => {
      expect(posted).toContainEqual({
        method: 'POST',
        url: 'http://localhost:5001/console/api/workspaces/current/network-access-groups',
        body: {
          name: 'Office',
          description: '',
          allowed_cidrs: ['10.0.0.0/8'],
        },
      })
    })
    expect(await screen.findByRole('button', { name: /Office/ })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled()
    expect(screen.getByRole('switch', { name: 'Web App' })).toHaveAttribute('aria-disabled', 'true')
    expect(posted.filter((request) => request.method === 'PUT')).toHaveLength(0)
    expect(getSearchParams().toString()).toBe(initialSearchParams)
  })

  it('sends paid users to Settings IP Policies from manage', async () => {
    const user = userEvent.setup()
    const { getSearchParams } = renderEntry({
      plan: 'professional',
      groups: [createNetworkAccessGroupFixture()],
    })

    await user.click(getChip())
    await user.click(screen.getByRole('button', { name: 'Manage IP policies' }))

    expect(getSearchParams().toString()).toBe('source=network-access&settings=ip-policies')
  })

  it('closes the first-time config on Cancel without opening settings', async () => {
    const user = userEvent.setup()
    const { getSearchParams } = renderEntry({ plan: 'professional' })

    await user.click(getChip())
    await user.click(screen.getByRole('button', { name: 'Cancel' }))

    await waitFor(() => {
      expect(screen.queryByText('No IP policies in this workspace yet')).not.toBeInTheDocument()
    })
    expect(getSearchParams().toString()).toBe(initialSearchParams)
  })

  it.each([
    { addressCount: 3, remainder: '1 more address' },
    { addressCount: 4, remainder: '2 more addresses' },
  ])('shows a saved policy summary with $remainder', async ({ addressCount, remainder }) => {
    const user = userEvent.setup()
    renderEntry({
      plan: 'professional',
      groups: [
        createNetworkAccessGroupFixture({
          allowed_cidrs: [
            '203.0.113.42/32',
            '198.51.100.0/24',
            '192.0.2.1/32',
            '192.0.2.2/32',
          ].slice(0, addressCount),
        }),
      ],
      binding: {
        id: 'binding-1',
        tenant_id: TEST_WORKSPACE_ID,
        app_id: 'app-1',
        enabled: true,
        group_id: TEST_NETWORK_ACCESS_GROUP_ID,
        access_points: ['webapp', 'service_api', 'mcp'],
        version: 2,
        created_at: '2026-01-01T00:00:00Z',
        updated_at: '2026-01-01T00:00:00Z',
      },
    })

    expect(within(getChip()).getByText('ON')).toBeInTheDocument()
    await user.click(getChip())
    expect(screen.getByText('Restricted to Internal Network')).toBeInTheDocument()
    expect(
      screen.getByText(`Allows 203.0.113.42/32, 198.51.100.0/24 and ${remainder}`),
    ).toBeInTheDocument()
    expect(screen.getByRole('switch', { name: 'Restrict by IP address' })).toBeChecked()
  })

  it('discards an unsaved first-time draft on Cancel', async () => {
    const user = userEvent.setup()
    renderEntry({ plan: 'professional', groups: [createNetworkAccessGroupFixture()] })

    await user.click(getChip())
    await user.click(screen.getByRole('button', { name: /Internal Network/ }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled())
    await user.click(screen.getByRole('switch', { name: 'Web App' }))
    await user.click(screen.getByRole('button', { name: 'Cancel' }))

    await waitFor(() => {
      expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument()
    })

    await user.click(getChip())
    expect(screen.getByRole('switch', { name: 'Web App' })).toBeChecked()
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled()
  })

  it('restores an unsaved first-time draft after Escape', async () => {
    const user = userEvent.setup()
    renderEntry({ plan: 'professional', groups: [createNetworkAccessGroupFixture()] })

    await user.click(getChip())
    await user.click(screen.getByRole('button', { name: /Internal Network/ }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled())
    await user.click(screen.getByRole('switch', { name: 'Web App' }))
    expect(screen.getByRole('switch', { name: 'Web App' })).not.toBeChecked()

    await user.keyboard('{Escape}')
    await waitFor(() => {
      expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument()
    })

    await user.click(getChip())
    expect(screen.getByRole('combobox', { name: 'IP Policy' })).toHaveTextContent(
      'Internal Network',
    )
    expect(screen.getByRole('switch', { name: 'Web App' })).not.toBeChecked()
    expect(screen.queryByRole('button', { name: 'Back' })).not.toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled())
  })

  it('restores an unsaved edit after Escape and keeps the saved chip', async () => {
    const user = userEvent.setup()
    renderEntry({
      plan: 'professional',
      groups: [createNetworkAccessGroupFixture()],
      binding: {
        id: 'binding-1',
        tenant_id: TEST_WORKSPACE_ID,
        app_id: 'app-1',
        enabled: true,
        group_id: TEST_NETWORK_ACCESS_GROUP_ID,
        access_points: ['webapp', 'service_api', 'mcp'],
        version: 2,
        created_at: '2026-01-01T00:00:00Z',
        updated_at: '2026-01-01T00:00:00Z',
      },
    })

    await user.click(getChip())
    await user.click(screen.getByRole('button', { name: 'Edit' }))
    await user.click(screen.getByRole('switch', { name: 'MCP Server' }))
    expect(screen.getByRole('switch', { name: 'MCP Server' })).not.toBeChecked()

    await user.keyboard('{Escape}')
    await waitFor(() => {
      expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument()
    })
    expect(within(getChip()).getByText('ON')).toBeInTheDocument()

    await user.click(getChip())
    expect(screen.queryByText('Restricted to Internal Network')).not.toBeInTheDocument()
    expect(screen.getByRole('switch', { name: 'MCP Server' })).not.toBeChecked()
    expect(screen.queryByRole('switch', { name: 'Trigger' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Back' })).toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled())
    expect(within(getChip()).getByText('ON')).toBeInTheDocument()
  })

  it('discards an unsaved edit on Cancel', async () => {
    const user = userEvent.setup()
    renderEntry({
      plan: 'professional',
      groups: [createNetworkAccessGroupFixture()],
      binding: {
        id: 'binding-1',
        tenant_id: TEST_WORKSPACE_ID,
        app_id: 'app-1',
        enabled: true,
        group_id: TEST_NETWORK_ACCESS_GROUP_ID,
        access_points: ['webapp', 'service_api', 'mcp'],
        version: 2,
        created_at: '2026-01-01T00:00:00Z',
        updated_at: '2026-01-01T00:00:00Z',
      },
    })

    await user.click(getChip())
    await user.click(screen.getByRole('button', { name: 'Edit' }))
    await user.click(screen.getByRole('switch', { name: 'MCP Server' }))
    await user.click(screen.getByRole('button', { name: 'Cancel' }))

    expect(screen.getByText('Restricted to Internal Network')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument()

    await user.keyboard('{Escape}')
    await waitFor(() => {
      expect(screen.queryByText('Restricted to Internal Network')).not.toBeInTheDocument()
    })

    await user.click(getChip())
    expect(screen.getByText('Restricted to Internal Network')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Edit' })).toBeInTheDocument()
  })

  it.each([false, true])(
    'closes and restores a draft with the Close button (configured: %s)',
    async (configured) => {
      const user = userEvent.setup()
      renderEntry({
        plan: 'professional',
        groups: [createNetworkAccessGroupFixture()],
        binding: configured ? createBinding() : null,
      })

      await user.click(getChip())
      if (configured) await user.click(screen.getByRole('button', { name: 'Edit' }))
      else await user.click(screen.getByRole('button', { name: /Internal Network/ }))
      await user.click(screen.getByRole('switch', { name: 'MCP Server' }))
      await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled())

      await user.click(screen.getByRole('button', { name: 'Close' }))
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
      expect(within(getChip()).getByText(configured ? 'ON' : 'Off')).toBeInTheDocument()

      await user.click(getChip())
      expect(screen.getByRole('combobox', { name: 'IP Policy' })).toHaveTextContent(
        'Internal Network',
      )
      expect(screen.getByRole('switch', { name: 'MCP Server' })).not.toBeChecked()
      await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled())
    },
  )

  it('closes a clean edit and reopens the saved preview with the Close button', async () => {
    const user = userEvent.setup()
    renderEntry({
      plan: 'professional',
      groups: [createNetworkAccessGroupFixture()],
      binding: createBinding(),
    })

    await user.click(getChip())
    await user.click(screen.getByRole('button', { name: 'Edit' }))
    await user.click(screen.getByRole('button', { name: 'Close' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    await user.click(getChip())
    expect(screen.getByText('Restricted to Internal Network')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument()
  })

  it('discards an unsaved edit on Back', async () => {
    const user = userEvent.setup()
    renderEntry({
      plan: 'professional',
      groups: [createNetworkAccessGroupFixture()],
      binding: {
        id: 'binding-1',
        tenant_id: TEST_WORKSPACE_ID,
        app_id: 'app-1',
        enabled: true,
        group_id: TEST_NETWORK_ACCESS_GROUP_ID,
        access_points: ['webapp', 'service_api', 'mcp'],
        version: 2,
        created_at: '2026-01-01T00:00:00Z',
        updated_at: '2026-01-01T00:00:00Z',
      },
    })

    await user.click(getChip())
    await user.click(screen.getByRole('button', { name: 'Edit' }))
    await user.click(screen.getByRole('switch', { name: 'MCP Server' }))
    await user.click(screen.getByRole('button', { name: 'Back' }))

    expect(screen.getByText('Restricted to Internal Network')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument()

    await user.keyboard('{Escape}')
    await waitFor(() => {
      expect(screen.queryByText('Restricted to Internal Network')).not.toBeInTheDocument()
    })

    await user.click(getChip())
    expect(screen.getByText('Restricted to Internal Network')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Edit' })).toBeInTheDocument()
  })

  it('does not restore a clean edit session after Escape', async () => {
    const user = userEvent.setup()
    renderEntry({
      plan: 'professional',
      groups: [createNetworkAccessGroupFixture()],
      binding: {
        id: 'binding-1',
        tenant_id: TEST_WORKSPACE_ID,
        app_id: 'app-1',
        enabled: true,
        group_id: TEST_NETWORK_ACCESS_GROUP_ID,
        access_points: ['webapp', 'service_api', 'mcp'],
        version: 2,
        created_at: '2026-01-01T00:00:00Z',
        updated_at: '2026-01-01T00:00:00Z',
      },
    })

    await user.click(getChip())
    await user.click(screen.getByRole('button', { name: 'Edit' }))
    expect(screen.getByRole('button', { name: 'Back' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled()

    await user.keyboard('{Escape}')
    await waitFor(() => {
      expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument()
    })

    await user.click(getChip())
    expect(screen.getByText('Restricted to Internal Network')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Edit' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Back' })).not.toBeInTheDocument()
  })
})

const capabilityCases = [
  {
    name: 'workflow',
    points: ['webapp', 'service_api', 'mcp', 'trigger'],
    labels: ['Web App', 'Backend Service API', 'MCP Server', 'Trigger'],
    absentLabels: [],
  },
  {
    name: 'legacy and chatflow',
    points: ['webapp', 'service_api', 'mcp'],
    labels: ['Web App', 'Backend Service API', 'MCP Server'],
    absentLabels: ['Trigger'],
  },
  {
    name: 'agent',
    points: ['webapp', 'service_api'],
    labels: ['Web App', 'Backend Service API'],
    absentLabels: ['MCP Server', 'Trigger'],
  },
] satisfies {
  name: string
  points: AppNetworkAccessGroupResponse['available_access_points']
  labels: string[]
  absentLabels: string[]
}[]

describe('supported access points and binding permission', () => {
  it.each(capabilityCases)(
    'shows and saves exactly the $name capabilities',
    async ({ points, labels }) => {
      const user = userEvent.setup()
      const requests: Record<string, unknown>[] = []
      const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
        const request = new Request(input, init)
        const metadata = metadataResponse(request)
        if (metadata) return metadata
        if (request.method === 'PUT') {
          const payload = await request.json()
          requests.push(payload)
          return Response.json({
            binding: createBinding({ ...payload, version: 1 }),
            available_access_points: points,
            effective_enabled: true,
          })
        }
        return Response.json({
          tenant_id: TEST_WORKSPACE_ID,
          app_id: 'app-1',
          entitled: true,
          binding: createBinding({ access_points: points }),
          available_access_points: points,
          effective_enabled: true,
        })
      })
      try {
        renderEntry({
          plan: 'professional',
          availableAccessPoints: points,
          groups: [createNetworkAccessGroupFixture()],
        })
        await user.click(getChip())
        expect(screen.getAllByRole('switch')).toHaveLength(labels.length)
        labels.forEach((label) => expect(screen.getByRole('switch', { name: label })).toBeChecked())
        await user.click(screen.getByRole('button', { name: /Internal Network/ }))
        await user.click(screen.getByRole('button', { name: 'Save' }))
        await waitFor(() =>
          expect(requests).toEqual([
            {
              enabled: true,
              group_id: TEST_NETWORK_ACCESS_GROUP_ID,
              access_points: points,
              expected_version: 0,
            },
          ]),
        )
      } finally {
        fetchSpy.mockRestore()
      }
    },
  )

  it.each(capabilityCases)(
    'shows full $name coverage in saved status',
    async ({ points, labels, absentLabels }) => {
      const user = userEvent.setup()
      renderEntry({
        plan: 'professional',
        availableAccessPoints: points,
        groups: [createNetworkAccessGroupFixture()],
        binding: createBinding({ access_points: points }),
      })
      expect(within(getChip()).getByText('ON')).toBeInTheDocument()
      await user.click(getChip())
      expect(
        screen.getByText(`Protecting all ${points.length} access points in service.`),
      ).toBeInTheDocument()
      labels.forEach((label) => expect(screen.getByText(label)).toBeInTheDocument())
      absentLabels.forEach((label) => expect(screen.queryByText(label)).not.toBeInTheDocument())
    },
  )

  it.each(capabilityCases)(
    'uses $name capabilities in the downgrade summary',
    async ({ points }) => {
      const user = userEvent.setup()
      renderEntry({
        plan: 'sandbox',
        availableAccessPoints: points,
        groups: [createNetworkAccessGroupFixture()],
        binding: createBinding({ access_points: points }),
      })
      await user.click(getChip())
      expect(
        screen.getByText(`Protects ${points.length} of ${points.length} access points`),
      ).toBeInTheDocument()
    },
  )

  it('asks editors to contact an owner or admin when no policies exist', async () => {
    const user = userEvent.setup()
    renderEntry({ plan: 'professional', role: 'editor' })
    await user.click(getChip())

    expect(
      screen.getByText('Ask a workspace member who can manage IP policies to create one.'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Create an IP policy' })).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /(?:Manage|View) IP policies/ }),
    ).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled()
    expect(screen.getByRole('switch', { name: 'Web App' })).toHaveAttribute('aria-disabled', 'true')
  })

  it('lets editors select and save an existing policy without allowing policy creation', async () => {
    const user = userEvent.setup()
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(
      async (input, init) =>
        metadataResponse(new Request(input, init)) ??
        Response.json({
          binding: createBinding(),
          available_access_points: ['webapp', 'service_api', 'mcp'],
          effective_enabled: true,
        }),
    )
    try {
      const { getSearchParams } = renderEntry({
        plan: 'professional',
        role: 'editor',
        groups: [createNetworkAccessGroupFixture()],
      })
      await user.click(getChip())
      expect(screen.queryByRole('button', { name: 'Create an IP policy' })).not.toBeInTheDocument()
      await user.click(screen.getByRole('button', { name: 'View IP policies' }))
      expect(getSearchParams().toString()).toBe('source=network-access&settings=ip-policies')
      await user.click(getChip())
      await user.click(screen.getByRole('button', { name: /Internal Network/ }))
      await user.click(screen.getByRole('button', { name: 'Save' }))
      await waitFor(() =>
        expect(
          fetchSpy.mock.calls.some(([input, init]) => new Request(input, init).method === 'PUT'),
        ).toBe(true),
      )
      const [input, init] = fetchSpy.mock.calls.find(
        ([input, init]) => new Request(input, init).method === 'PUT',
      )!
      expect(new Request(input, init).method).toBe('PUT')
    } finally {
      fetchSpy.mockRestore()
    }
  })

  it.each(['owner', 'admin', 'editor'] as const)(
    'lets %s pause and resume while preserving scopes and versions',
    async (role) => {
      const user = userEvent.setup()
      const availableAccessPoints = ['webapp', 'service_api', 'mcp'] as const
      let binding = createBinding({ access_points: ['webapp', 'mcp'] })
      const payloads: unknown[] = []
      const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
        const request = new Request(input, init)
        const metadata = metadataResponse(request)
        if (metadata) return metadata
        if (request.url.endsWith('/workspaces/current/network-access-groups'))
          return Response.json({
            tenant_id: TEST_WORKSPACE_ID,
            entitled: true,
            groups: [createNetworkAccessGroupFixture()],
          })
        if (request.method === 'PUT') {
          const payload = await request.json()
          payloads.push(payload)
          binding = createBinding({ ...payload, version: binding.version + 1 })
          return Response.json({
            binding,
            available_access_points: availableAccessPoints,
            effective_enabled: binding.enabled,
          })
        }
        return Response.json({
          tenant_id: TEST_WORKSPACE_ID,
          app_id: 'app-1',
          entitled: true,
          binding,
          available_access_points: availableAccessPoints,
          effective_enabled: binding.enabled,
        })
      })
      try {
        renderEntry({
          plan: 'professional',
          role,
          groups: [createNetworkAccessGroupFixture()],
          binding,
        })
        await user.click(getChip())
        await user.click(screen.getByRole('switch', { name: 'Restrict by IP address' }))
        expect(
          screen.getByRole('alertdialog', { name: 'Turn off IP access control?' }),
        ).toHaveAccessibleDescription(
          'All access points will be reachable from any IP address. Your configuration will be kept.',
        )
        expect(payloads).toHaveLength(0)
        await user.click(screen.getByRole('button', { name: 'Turn off' }))
        await waitFor(() =>
          expect(payloads).toEqual([
            {
              enabled: false,
              group_id: TEST_NETWORK_ACCESS_GROUP_ID,
              access_points: ['webapp', 'mcp'],
              expected_version: 2,
            },
          ]),
        )
        await waitFor(() =>
          expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument(),
        )
        expect(screen.getByRole('switch', { name: 'Restrict by IP address' })).not.toBeChecked()
        expect(
          screen.getByText('Paused — Internal Network is configured but not enforcing'),
        ).toBeInTheDocument()
        expect(within(getChip()).getByText('Pause')).toBeInTheDocument()
        expect(screen.queryByText(/Protecting/)).not.toBeInTheDocument()
        expect(screen.queryByRole('button', { name: 'Cancel' })).not.toBeInTheDocument()
        await waitFor(() =>
          expect(screen.getByRole('switch', { name: 'Restrict by IP address' })).toBeEnabled(),
        )
        await user.click(screen.getByRole('switch', { name: 'Restrict by IP address' }))
        await waitFor(() => expect(payloads).toHaveLength(2))
        expect(payloads[1]).toEqual({
          enabled: true,
          group_id: TEST_NETWORK_ACCESS_GROUP_ID,
          access_points: ['webapp', 'mcp'],
          expected_version: 3,
        })
        await waitFor(() => expect(within(getChip()).getByText('2 of 3')).toBeInTheDocument())
        expect(screen.getByRole('switch', { name: 'Restrict by IP address' })).toBeChecked()
        expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
        await waitFor(() =>
          expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument(),
        )
      } finally {
        fetchSpy.mockRestore()
      }
    },
  )

  it('shows a paid read-only binding without a downgrade or editing controls', async () => {
    const user = userEvent.setup()
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
    try {
      renderEntry({
        plan: 'professional',
        canEditBinding: false,
        groups: [createNetworkAccessGroupFixture()],
        binding: createBinding(),
      })
      await user.click(getChip())
      expect(screen.getByText('Restricted to Internal Network')).toBeInTheDocument()
      expect(screen.getByRole('switch', { name: 'Restrict by IP address' })).toHaveAttribute(
        'aria-disabled',
        'true',
      )
      expect(screen.queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument()
      expect(screen.queryByText('This app is no longer protected')).not.toBeInTheDocument()
      expect(
        screen.queryByRole('button', { name: 'Turn on Access Control' }),
      ).not.toBeInTheDocument()
      await user.click(screen.getByRole('switch', { name: 'Restrict by IP address' }))
      expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
      expect(fetchSpy).not.toHaveBeenCalled()
    } finally {
      fetchSpy.mockRestore()
    }
  })

  it('discards unsaved policy and scope edits when binding permission is revoked', async () => {
    const user = userEvent.setup()
    const rendered = renderEntry({
      plan: 'professional',
      groups: [
        createNetworkAccessGroupFixture(),
        createNetworkAccessGroupFixture({ id: 'group-2', name: 'Office' }),
      ],
      binding: createBinding(),
    })
    await user.click(getChip())
    await user.click(screen.getByRole('button', { name: 'Edit' }))
    await user.click(screen.getByRole('combobox', { name: 'IP Policy' }))
    await user.click(screen.getByRole('option', { name: /Office/ }))
    await user.click(screen.getByRole('switch', { name: 'MCP Server' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled())

    rendered.rerender(
      <AccessControlEntry
        appMode="chat"
        appId="app-1"
        appIcon={null}
        isPublished={false}
        canEditBinding={false}
      />,
    )
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await user.click(getChip())
    expect(screen.getByText('Restricted to Internal Network')).toBeInTheDocument()
    expect(screen.getByText('Protecting all 3 access points in service.')).toBeInTheDocument()
    expect(screen.queryByText('Office')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument()
    expect(screen.getByRole('switch', { name: 'Restrict by IP address' })).toHaveAttribute(
      'aria-disabled',
      'true',
    )

    rendered.rerender(
      <AccessControlEntry
        appMode="chat"
        appId="app-1"
        appIcon={null}
        isPublished={false}
        canEditBinding
      />,
    )
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await user.click(getChip())
    expect(screen.getByText('Restricted to Internal Network')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Edit' }))
    expect(screen.getByRole('combobox', { name: 'IP Policy' })).toHaveTextContent(
      'Internal Network',
    )
    expect(screen.getByRole('switch', { name: 'MCP Server' })).toBeChecked()
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled()
  })

  it('closes an outstanding pause confirmation when binding permission is revoked', async () => {
    const user = userEvent.setup()
    const rendered = renderEntry({
      plan: 'professional',
      groups: [createNetworkAccessGroupFixture()],
      binding: createBinding(),
    })
    await user.click(getChip())
    await user.click(screen.getByRole('switch', { name: 'Restrict by IP address' }))
    expect(screen.getByRole('alertdialog')).toBeInTheDocument()

    rendered.rerender(
      <AccessControlEntry
        appMode="chat"
        appId="app-1"
        appIcon={null}
        isPublished={false}
        canEditBinding={false}
      />,
    )
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    await user.click(getChip())
    expect(screen.getByRole('switch', { name: 'Restrict by IP address' })).toBeChecked()
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument()

    rendered.rerender(
      <AccessControlEntry
        appMode="chat"
        appId="app-1"
        appIcon={null}
        isPublished={false}
        canEditBinding
      />,
    )
    await user.click(getChip())
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(screen.getByRole('switch', { name: 'Restrict by IP address' })).toBeChecked()
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument()
  })

  it('keeps first-time binding controls read-only when app edits are forbidden', async () => {
    const user = userEvent.setup()
    renderEntry({
      plan: 'professional',
      canEditBinding: false,
      groups: [createNetworkAccessGroupFixture()],
    })
    await user.click(getChip())
    expect(screen.getByRole('button', { name: /Internal Network/ })).toBeDisabled()
    expect(screen.getByRole('switch', { name: 'Web App' })).toHaveAttribute('aria-disabled', 'true')
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument()
  })

  it('hides the entry from Dataset Operators', () => {
    renderEntry({ plan: 'professional', role: 'dataset_operator' })
    expect(screen.queryByRole('button', { name: /Access Control/ })).not.toBeInTheDocument()
  })

  it('does not create an editable fallback when available access points are empty', () => {
    renderEntry({ plan: 'professional', availableAccessPoints: [] })
    expect(screen.queryByRole('button', { name: /Access Control/ })).not.toBeInTheDocument()
  })

  it('discards the previous app draft when the App ID changes', async () => {
    const user = userEvent.setup()
    const rendered = renderEntry({
      plan: 'professional',
      groups: [createNetworkAccessGroupFixture()],
    })
    seedAppNetworkAccessGroup(rendered.queryClient, 'app-2', {
      available_access_points: ['webapp', 'service_api'],
    })
    await user.click(getChip())
    await user.click(screen.getByRole('button', { name: /Internal Network/ }))
    await user.click(screen.getByRole('switch', { name: 'Web App' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled())
    rendered.rerender(
      <AccessControlEntry
        appMode="chat"
        appId="app-2"
        appIcon={null}
        isPublished={false}
        canEditBinding
      />,
    )
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    await user.click(getChip())
    expect(screen.getByRole('switch', { name: 'Web App' })).toBeChecked()
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled()
    expect(screen.queryByRole('switch', { name: 'MCP Server' })).not.toBeInTheDocument()
  })

  it.each([
    {
      name: 'failed binding query',
      response: () => Response.json({ message: 'Service unavailable' }, { status: 503 }),
      status: 'error',
    },
    {
      name: 'missing capability field',
      response: () =>
        Response.json({
          tenant_id: TEST_WORKSPACE_ID,
          app_id: 'app-1',
          entitled: true,
          binding: null,
          effective_enabled: false,
        }),
      status: 'success',
    },
  ])('does not enable editing after $name', async ({ response, status }) => {
    const queryClient = createConsoleQueryClient()
    seedNetworkAccessGroups(queryClient, { entitled: true })
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => response())
    try {
      const { wrapper: UrlState } = createNuqsTestWrapper({
        searchParams: initialSearchParams,
      })
      renderWithConsoleQuery(
        <UrlState>
          <AccessControlEntry
            appMode="chat"
            appId="app-1"
            appIcon={null}
            isPublished={false}
            canEditBinding
          />
        </UrlState>,
        {
          queryClient,
          systemFeatures: { deployment_edition: 'CLOUD' },
        },
      )
      await waitFor(() =>
        expect(
          queryClient.getQueryState(
            consoleQuery.apps.byAppId.networkAccessGroup.get.queryKey({
              input: { params: { app_id: 'app-1' } },
            }),
          )?.status,
        ).toBe(status),
      )
      expect(screen.queryByRole('button', { name: /Access Control/ })).not.toBeInTheDocument()
      expect(fetchSpy).toHaveBeenCalledTimes(1)
    } finally {
      fetchSpy.mockRestore()
    }
  })
})

const setupBindingServer = (initialBinding: AppNetworkAccessGroupBindingResponse | null = null) => {
  const state = {
    binding: initialBinding,
    groups: [createNetworkAccessGroupFixture()],
    check: { allowed: false, client_ip: '203.0.113.42', policy_version: 1 },
    checkStatus: 200,
    checks: 0,
    writes: [] as Record<string, unknown>[],
    put: undefined as (() => Promise<Response>) | undefined,
    createStatus: 201,
  }
  vi.mocked(globalThis.fetch).mockImplementation(async (input, init) => {
    const request = new Request(input, init)
    if (request.url.endsWith('/check-current-ip')) {
      state.checks += 1
      return Response.json(
        state.checkStatus === 200 ? state.check : { message: 'IP unavailable' },
        { status: state.checkStatus },
      )
    }
    if (request.url.endsWith('/current-ip'))
      return Response.json({ client_ip: state.check.client_ip })
    if (request.method === 'PUT') {
      const payload = await request.json()
      state.writes.push(payload)
      if (state.put) return state.put()
      state.binding = createBinding({ ...payload, version: (state.binding?.version ?? 0) + 1 })
      return Response.json({ binding: state.binding, effective_enabled: state.binding.enabled })
    }
    if (request.url.endsWith('/network-access-groups')) {
      if (request.method === 'POST') {
        if (state.createStatus !== 201)
          return Response.json({ message: 'Creation failed' }, { status: state.createStatus })
        const group = createNetworkAccessGroupFixture({
          ...(await request.json()),
          id: 'new-policy',
        })
        state.groups = [...state.groups, group]
        return Response.json({ group }, { status: 201 })
      }
      return Response.json({ tenant_id: TEST_WORKSPACE_ID, entitled: true, groups: state.groups })
    }
    return Response.json({
      tenant_id: TEST_WORKSPACE_ID,
      app_id: 'app-1',
      entitled: true,
      binding: state.binding,
      effective_enabled: state.binding?.enabled ?? false,
      available_access_points: ['webapp', 'service_api', 'mcp'],
    })
  })
  return state
}

const openSelectedConfig = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.click(getChip())
  await user.click(screen.getByRole('button', { name: /Internal Network/ }))
}

const lockoutWarning = "Your IP (203.0.113.42) isn't in this policy. You may lose access."

describe('trusted IP checks before saving', () => {
  it.each([
    [403, 'paid_plan_required', 'plan'],
    [403, 'forbidden', 'permission'],
    [503, 'billing_unavailable', 'network'],
    [409, 'network_access_version_conflict', 'other'],
  ] as const)(
    'reports one failed save for the submitted draft after HTTP %s %s',
    async (status, code, failReason) => {
      const user = userEvent.setup()
      const server = setupBindingServer()
      server.check.allowed = true
      server.put = async () => Response.json({ code, message: 'Backend text', status }, { status })
      renderEntry({ plan: 'professional', groups: server.groups })
      await openSelectedConfig(user)
      await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled())
      await user.click(screen.getByRole('button', { name: 'Save' }))
      await waitFor(() =>
        expect(
          vi.mocked(trackEvent).mock.calls.filter(([event]) => event === 'access_control_save'),
        ).toEqual([
          [
            'access_control_save',
            {
              app_id: 'app-1',
              app_mode: 'chat',
              access_point_total: 3,
              result: 'failed',
              fail_reason: failReason,
              is_first_config: true,
              policy_id: TEST_NETWORK_ACCESS_GROUP_ID,
              protected_access_points: ['web_app', 'service_api', 'mcp_server'],
              protected_count: 3,
              is_current_ip_included: true,
            },
          ],
        ]),
      )
    },
  )

  it('reports the original save once even when its component unmounts before the response', async () => {
    const user = userEvent.setup()
    const server = setupBindingServer()
    server.check.allowed = true
    let resolveSave!: (response: Response) => void
    server.put = () =>
      new Promise<Response>((resolve) => {
        resolveSave = resolve
      })
    const view = renderEntry({ plan: 'professional', groups: server.groups })
    await openSelectedConfig(user)
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled())
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(server.writes).toHaveLength(1))
    view.unmount()
    await act(async () =>
      resolveSave(Response.json({ binding: createBinding(), effective_enabled: true })),
    )
    await waitFor(() =>
      expect(
        vi.mocked(trackEvent).mock.calls.filter(([event]) => event === 'access_control_save'),
      ).toEqual([
        [
          'access_control_save',
          {
            app_id: 'app-1',
            app_mode: 'chat',
            access_point_total: 3,
            result: 'success',
            is_first_config: true,
            policy_id: TEST_NETWORK_ACCESS_GROUP_ID,
            protected_access_points: ['web_app', 'service_api', 'mcp_server'],
            protected_count: 3,
            is_current_ip_included: true,
          },
        ],
      ]),
    )
  })
  it('applies policy and scope edits to a live app only after Save', async () => {
    const user = userEvent.setup()
    const server = setupBindingServer(createBinding())
    server.groups.push(createNetworkAccessGroupFixture({ id: 'group-2', name: 'Office' }))
    server.check.allowed = true
    renderEntry({
      plan: 'professional',
      groups: server.groups,
      binding: server.binding,
      isPublished: true,
    })

    await user.click(getChip())
    await user.click(screen.getByRole('button', { name: 'Edit' }))
    expect(screen.queryByRole('switch', { name: 'Restrict by IP address' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('combobox', { name: 'IP Policy' }))
    await user.click(screen.getByRole('option', { name: /Office/ }))
    await user.click(screen.getByRole('switch', { name: 'MCP Server' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled())

    expect(server.writes).toHaveLength(0)
    expect(server.binding).toMatchObject({
      enabled: true,
      group_id: TEST_NETWORK_ACCESS_GROUP_ID,
      access_points: ['webapp', 'service_api', 'mcp'],
    })
    expect(within(getChip()).getByText('ON')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(server.writes).toEqual([
        {
          enabled: true,
          group_id: 'group-2',
          access_points: ['webapp', 'service_api'],
          expected_version: 2,
        },
      ]),
    )
    expect(await screen.findByText('Restricted to Office')).toBeInTheDocument()
    expect(trackEvent).toHaveBeenCalledWith('access_control_save', {
      app_id: 'app-1',
      app_mode: 'chat',
      access_point_total: 3,
      result: 'success',
      is_first_config: false,
      policy_id: 'group-2',
      protected_access_points: ['web_app', 'service_api'],
      protected_count: 2,
      is_current_ip_included: true,
    })
  })

  const preparePausedPolicySave = async (allowed: boolean) => {
    const user = userEvent.setup()
    const server = setupBindingServer(createBinding({ enabled: false }))
    server.check.allowed = allowed
    renderEntry({
      plan: 'professional',
      groups: server.groups,
      binding: server.binding,
      isPublished: true,
    })
    await user.click(getChip())
    await user.click(screen.getByRole('button', { name: 'Edit' }))
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled()
    await user.click(screen.getByRole('switch', { name: 'MCP Server' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled())
    expect(within(getChip()).getByText('Pause')).toBeInTheDocument()
    expect(server.writes).toHaveLength(0)
    const checksBeforeSave = server.checks
    await user.click(screen.getByRole('button', { name: 'Save' }))
    return { user, server, checksBeforeSave }
  }

  const expectPausedPolicySaved = async (
    server: ReturnType<typeof setupBindingServer>,
    checksBeforeSave: number,
  ) => {
    await waitFor(() =>
      expect(server.writes).toEqual([
        {
          enabled: true,
          group_id: TEST_NETWORK_ACCESS_GROUP_ID,
          access_points: ['webapp', 'service_api'],
          expected_version: 2,
        },
      ]),
    )
    expect(server.checks).toBeGreaterThan(checksBeforeSave)
    expect(await screen.findByRole('switch', { name: 'Restrict by IP address' })).toBeChecked()
    expect(within(getChip()).getByText('2 of 3')).toBeInTheDocument()
  }

  it('enables a paused policy after saving edits with a fresh IP check when allowed', async () => {
    const { server, checksBeforeSave } = await preparePausedPolicySave(true)
    await expectPausedPolicySaved(server, checksBeforeSave)
  })

  it('enables a paused policy after confirming a fresh IP check denial on save', async () => {
    const { user, server, checksBeforeSave } = await preparePausedPolicySave(false)
    const dialog = await screen.findByRole('alertdialog', { name: 'Save without your own IP?' })
    expect(server.writes).toHaveLength(0)
    await user.click(within(dialog).getByRole('button', { name: 'Save anyway' }))
    await expectPausedPolicySaved(server, checksBeforeSave)
  })

  const openPublishedConfigForSave = async (allowed: boolean) => {
    const user = userEvent.setup()
    const server = setupBindingServer()
    server.check.allowed = allowed
    renderEntry({ plan: 'professional', groups: server.groups, isPublished: true })
    await openSelectedConfig(user)
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled())
    return { user, server }
  }

  const expectPublishedSaveTracked = async (allowed: boolean) => {
    await waitFor(() =>
      expect(trackEvent).toHaveBeenCalledWith('access_control_save', {
        app_id: 'app-1',
        app_mode: 'chat',
        access_point_total: 3,
        result: 'success',
        is_first_config: true,
        policy_id: TEST_NETWORK_ACCESS_GROUP_ID,
        protected_access_points: ['web_app', 'service_api', 'mcp_server'],
        protected_count: 3,
        is_current_ip_included: allowed,
      }),
    )
    expect(
      vi.mocked(trackEvent).mock.calls.filter(([event]) => event === 'access_control_entry_click'),
    ).toHaveLength(1)
    expect(
      vi.mocked(trackEvent).mock.calls.filter(([event]) => event === 'access_control_save'),
    ).toHaveLength(1)
    expect(
      vi.mocked(trackEvent).mock.calls.some(([, props]) => props?.action === 'edit_abandoned'),
    ).toBe(false)
  }

  it('saves immediately without confirmation when the server match allows the current IP', async () => {
    const { user, server } = await openPublishedConfigForSave(true)
    expect(screen.queryByText(lockoutWarning)).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(server.writes).toHaveLength(1))
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    await expectPublishedSaveTracked(true)
  })

  it('confirms a published denial before saving when the server match excludes the current IP', async () => {
    const { user, server } = await openPublishedConfigForSave(false)
    expect(screen.getByText(lockoutWarning)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Save' }))
    const dialog = await screen.findByRole('alertdialog', { name: 'Save without your own IP?' })
    expect(within(dialog).getByText(lockoutWarning)).toBeInTheDocument()
    expect(server.writes).toHaveLength(0)
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(await screen.findByRole('button', { name: 'Save' })).toBeInTheDocument()
    expect(server.writes).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await user.click(await screen.findByRole('button', { name: 'Save anyway' }))
    await waitFor(() => expect(server.writes).toHaveLength(1))
    await expectPublishedSaveTracked(false)
  })

  it('warns but saves an unpublished draft without confirmation', async () => {
    const user = userEvent.setup()
    const server = setupBindingServer()
    renderEntry({ plan: 'professional', groups: server.groups })
    await openSelectedConfig(user)
    expect(await screen.findByText(lockoutWarning)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(server.writes).toHaveLength(1))
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(server.checks).toBeGreaterThanOrEqual(2)
  })

  it('explains a failed recheck inside the lockout confirmation', async () => {
    const user = userEvent.setup()
    const server = setupBindingServer()
    renderEntry({ plan: 'professional', groups: server.groups, isPublished: true })
    await openSelectedConfig(user)
    await screen.findByText(lockoutWarning)
    await user.click(screen.getByRole('button', { name: 'Save' }))
    const dialog = await screen.findByRole('alertdialog')
    server.checkStatus = 503
    await user.click(within(dialog).getByRole('button', { name: 'Save anyway' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      'Unable to check your IP address. Please try again.',
    )
    expect(server.writes).toHaveLength(0)
  })

  it('requires renewed confirmation when the policy changes before Save anyway', async () => {
    const user = userEvent.setup()
    const server = setupBindingServer()
    renderEntry({ plan: 'professional', groups: server.groups, isPublished: true })
    await openSelectedConfig(user)
    await screen.findByText(lockoutWarning)
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await screen.findByRole('alertdialog')
    server.check.policy_version = 2
    await user.click(screen.getByRole('button', { name: 'Save anyway' }))
    expect(
      await screen.findByText('This policy changed. Review the warning before saving again.'),
    ).toBeInTheDocument()
    expect(server.writes).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: 'Save anyway' }))
    await waitFor(() => expect(server.writes).toHaveLength(1))
  })

  it('blocks saving on an unavailable IP check and recovers through Retry', async () => {
    const user = userEvent.setup()
    const server = setupBindingServer()
    server.checkStatus = 503
    renderEntry({ plan: 'professional', groups: server.groups, isPublished: true })
    await openSelectedConfig(user)
    expect(
      await screen.findByText('Unable to check your IP address. Please try again.'),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled()
    expect(server.writes).toHaveLength(0)
    server.checkStatus = 200
    server.check.allowed = true
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled())
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(server.writes).toHaveLength(1))
  })

  it('does not write when the fresh save check fails after a successful initial check', async () => {
    const user = userEvent.setup()
    const server = setupBindingServer()
    server.check.allowed = true
    renderEntry({ plan: 'professional', groups: server.groups, isPublished: true })
    await openSelectedConfig(user)
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled())
    server.checkStatus = 503
    await user.click(screen.getByRole('button', { name: 'Save' }))
    expect(
      await screen.findByText('Unable to check your IP address. Please try again.'),
    ).toBeInTheDocument()
    expect(server.writes).toHaveLength(0)
  })
})

describe('immediate pause and resume', () => {
  it('cancels pause without writing or changing the saved status', async () => {
    const user = userEvent.setup()
    const server = setupBindingServer(createBinding())
    renderEntry({ plan: 'professional', groups: server.groups, binding: server.binding })
    await user.click(getChip())
    await user.click(screen.getByRole('switch', { name: 'Restrict by IP address' }))
    await user.click(
      within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Cancel' }),
    )
    expect(screen.getByRole('switch', { name: 'Restrict by IP address' })).toBeChecked()
    expect(server.writes).toHaveLength(0)
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument()
  })

  const startPausedToggleFailure = async () => {
    const user = userEvent.setup()
    const server = setupBindingServer(createBinding({ access_points: ['webapp', 'mcp'] }))
    let finish!: (response: Response) => void
    server.put = () =>
      new Promise<Response>((resolve) => {
        finish = resolve
      })
    renderEntry({ plan: 'professional', groups: server.groups, binding: server.binding })
    await user.click(getChip())
    await user.click(screen.getByRole('switch', { name: 'Restrict by IP address' }))
    await user.click(screen.getByRole('button', { name: 'Turn off' }))
    const toggle = screen.getByRole('switch', { name: 'Restrict by IP address' })
    await waitFor(() => expect(toggle).toHaveAttribute('aria-disabled', 'true'))
    await user.click(toggle)
    expect(server.writes).toEqual([
      {
        enabled: false,
        group_id: TEST_NETWORK_ACCESS_GROUP_ID,
        access_points: ['webapp', 'mcp'],
        expected_version: 2,
      },
    ])
    expect(
      vi.mocked(trackEvent).mock.calls.filter(([event]) => event === 'access_control_save'),
    ).toHaveLength(0)
    expect(
      vi
        .mocked(trackEvent)
        .mock.calls.filter(([, props]) => String(props?.action).startsWith('turn_off_'))
        .map(([, props]) => props?.action),
    ).toEqual(['turn_off_attempted', 'turn_off_confirmed'])
    return { user, server, toggle, resolvePendingPut: (response: Response) => finish(response) }
  }

  const expectPausedToggleFailureSettled = async (
    toggle: HTMLElement,
    resolvePendingPut: (response: Response) => void,
    body: Record<string, unknown>,
    status: number,
  ) => {
    await act(async () => resolvePendingPut(Response.json(body, { status })))
    await waitFor(() => expect(toggle).not.toHaveAttribute('aria-disabled', 'true'))
    expect(toggle).toBeChecked()
    expect(within(getChip()).getByText('2 of 3')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument()
  }

  it('keeps the saved state and prevents duplicate requests when pause fails (500)', async () => {
    const { toggle, resolvePendingPut } = await startPausedToggleFailure()
    await expectPausedToggleFailureSettled(
      toggle,
      resolvePendingPut,
      { message: 'Unable to pause' },
      500,
    )
  })

  it('keeps the saved state and refreshes expected_version when pause fails (409)', async () => {
    const { user, server, toggle, resolvePendingPut } = await startPausedToggleFailure()
    server.binding = createBinding({ version: 3, access_points: ['webapp', 'mcp'] })
    await expectPausedToggleFailureSettled(
      toggle,
      resolvePendingPut,
      { code: 'network_access_version_conflict', message: 'Unable to pause', status: 409 },
      409,
    )
    await user.click(toggle)
    await user.click(screen.getByRole('button', { name: 'Turn off' }))
    await waitFor(() => expect(server.writes[1]).toMatchObject({ expected_version: 3 }))
    await act(async () =>
      resolvePendingPut(Response.json({ message: 'Unable to pause' }, { status: 500 })),
    )
  })
})

describe('returning from policy creation', () => {
  it('keeps a reopened policy form when the previous creation finishes', async () => {
    const user = userEvent.setup()
    const server = setupBindingServer()
    const fetchDefault = vi.mocked(globalThis.fetch).getMockImplementation()!
    let finish!: (response: Response) => void
    vi.mocked(globalThis.fetch).mockImplementation((input, init) =>
      new Request(input, init).method === 'POST'
        ? new Promise<Response>((resolve) => {
            finish = resolve
          })
        : fetchDefault(input, init),
    )
    renderEntry({ plan: 'professional', groups: server.groups })
    await openSelectedConfig(user)
    await user.click(screen.getByRole('combobox', { name: 'IP Policy' }))
    await user.click(screen.getByRole('option', { name: 'Create an IP policy' }))
    await user.type(screen.getByRole('textbox', { name: 'Name' }), 'First')
    await user.click(screen.getByPlaceholderText('10.0.0.0/8'))
    await user.paste('10.0.0.0/8')
    await user.click(screen.getByRole('button', { name: 'Create' }))
    await waitFor(() => expect(finish).toBeDefined())
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    await user.click(screen.getByRole('combobox', { name: 'IP Policy' }))
    await user.click(screen.getByRole('option', { name: 'Create an IP policy' }))
    await user.type(screen.getByRole('textbox', { name: 'Name' }), 'Second')
    await act(async () =>
      finish(
        Response.json(
          { group: createNetworkAccessGroupFixture({ id: 'new-policy', name: 'First' }) },
          { status: 201 },
        ),
      ),
    )
    await waitFor(() =>
      expect(trackEvent).toHaveBeenCalledWith('ip_policy_save', {
        app_id: 'app-1',
        app_mode: 'chat',
        mode: 'create',
        source: 'access_control_dropdown',
        result: 'success',
        policy_id: 'new-policy',
        entry_count: 1,
        validation_error_types: [],
      }),
    )
    expect(screen.getByRole('textbox', { name: 'Name' })).toHaveValue('Second')
    expect(
      vi.mocked(trackEvent).mock.calls.filter(([, props]) => props?.action === 'edit_abandoned'),
    ).toHaveLength(0)
  })

  const openCreatePolicyDialogFromDraft = async () => {
    const user = userEvent.setup()
    const server = setupBindingServer()
    renderEntry({ plan: 'professional', groups: server.groups })
    await openSelectedConfig(user)
    await screen.findByText(lockoutWarning)
    await user.click(screen.getByRole('switch', { name: 'MCP Server' }))
    await user.click(screen.getByRole('combobox', { name: 'IP Policy' }))
    await user.click(screen.getByRole('option', { name: 'Create an IP policy' }))
    const dialog = await screen.findByRole('dialog')
    return { user, server, dialog }
  }

  const expectDraftPreservedAfterReturn = async (server: ReturnType<typeof setupBindingServer>) => {
    const select = await screen.findByRole('combobox', { name: 'IP Policy' })
    expect(select).toHaveTextContent('Internal Network')
    expect(screen.getByRole('switch', { name: 'MCP Server' })).not.toBeChecked()
    expect(server.writes).toHaveLength(0)
  }

  it('preserves the selected policy and scope draft after create', async () => {
    const { user, server, dialog } = await openCreatePolicyDialogFromDraft()
    await user.type(within(dialog).getByRole('textbox', { name: 'Name' }), 'New Office')
    await user.type(within(dialog).getByPlaceholderText('10.0.0.0/8'), '10.0.0.0/8')
    await user.click(within(dialog).getByRole('button', { name: 'Create' }))
    const select = await screen.findByRole('combobox', { name: 'IP Policy' })
    expect(select).toHaveTextContent('Internal Network')
    expect(await screen.findByRole('option', { name: /New Office/ })).toHaveAttribute(
      'aria-selected',
      'false',
    )
    await user.keyboard('{Escape}')
    expect(screen.getByRole('switch', { name: 'MCP Server' })).not.toBeChecked()
    expect(server.writes).toHaveLength(0)
  })

  it('preserves the selected policy and scope draft after cancel', async () => {
    const { user, server, dialog } = await openCreatePolicyDialogFromDraft()
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await expectDraftPreservedAfterReturn(server)
  })

  it('preserves the selected policy and scope draft after failure', async () => {
    const { user, server, dialog } = await openCreatePolicyDialogFromDraft()
    await user.type(within(dialog).getByRole('textbox', { name: 'Name' }), 'New Office')
    await user.type(within(dialog).getByPlaceholderText('10.0.0.0/8'), '10.0.0.0/8')
    server.createStatus = 500
    await user.click(within(dialog).getByRole('button', { name: 'Create' }))
    await waitFor(() =>
      expect(within(dialog).getByRole('button', { name: 'Create' })).not.toHaveAttribute(
        'aria-disabled',
        'true',
      ),
    )
    expect(dialog).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await expectDraftPreservedAfterReturn(server)
  })
})
