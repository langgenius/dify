import type { AppMode } from '@dify/contracts/api/console/apps/types.gen'
import type { DeploymentEdition } from '@dify/contracts/api/console/system-features/types.gen'
import type {
  AppEnvironment,
  BuiltInSuspension,
} from '@dify/contracts/enterprise-app-deploy/types.gen'
import type { ReactNode } from 'react'
import { EnvironmentStatus } from '@dify/contracts/enterprise-app-deploy/types.gen'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { consoleQuery } from '@/service/console'
import { seedAccountProfileQuery } from '@/test/console/account-profile'
import { seedCurrentWorkspaceQuery } from '@/test/console/current-workspace'
import {
  createNetworkAccessGroupFixture,
  seedAppNetworkAccessGroup,
  seedNetworkAccessGroups,
} from '@/test/console/network-access'
import { seedFeatures, seedSystemFeatures } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { render as renderWithoutRouter } from '@/test/console/render'
import {
  createAppDetailFixture,
  createAppModelConfigFixture,
  createAppSiteFixture,
} from '@/test/fixtures/app'
import { createRouterTestRenderer } from '@/test/navigation'
import { createTestQueryClient } from '@/test/query-client'
import { AppACLPermission } from '@/utils/permission'
import AccessPoint from '..'
import { seedAccessPointQueries } from './access-point-query-fixtures'

const render = createRouterTestRenderer(renderWithoutRouter)

let appMode: AppMode = 'workflow'
let appPublished = false
let appPermissionKeys: string[] = [AppACLPermission.AccessPointView]
const mockConsoleState = vi.hoisted(() => ({
  userProfile: { id: 'user-1' },
  workspacePermissionKeys: [] as string[],
}))

vi.mock('react-i18next', async () => {
  const { createReactI18nextMock } = await import('@/test/i18n-mock')
  const { default: translations } = await import('@/i18n/locales/en-US/deployments.json')
  return createReactI18nextMock({
    ...translations,
    'operation.save': 'Save',
    'workflow.nodes.common.memories.builtIn': 'Built-in',
  })
})

vi.mock('@/context/permission-state', async () => {
  const { createPermissionStateModuleMock } = await import('@/test/console/state-fixture')
  return createPermissionStateModuleMock(() => mockConsoleState)
})

const appEnvironments: AppEnvironment[] = [
  {
    id: 'staging',
    display_name: 'Staging',
    description: '',
    status: EnvironmentStatus.ENVIRONMENT_STATUS_READY,
    in_use: true,
  },
  {
    id: 'canary',
    display_name: 'Canary',
    description: '',
    status: EnvironmentStatus.ENVIRONMENT_STATUS_READY,
    in_use: true,
  },
  {
    id: 'qa',
    display_name: 'Quality Assurance',
    description: '',
    status: EnvironmentStatus.ENVIRONMENT_STATUS_READY,
    in_use: false,
  },
]

const renderAccessPoint = ({
  builtInSuspension,
  environments = appEnvironments,
  searchParams = '',
  edition = 'ENTERPRISE',
  enableAppDeploy = edition === 'ENTERPRISE',
}: {
  builtInSuspension?: BuiltInSuspension
  environments?: AppEnvironment[]
  searchParams?: string
  edition?: DeploymentEdition
  enableAppDeploy?: boolean
} = {}) => {
  const queryClient = createTestQueryClient()
  seedAccessPointQueries(queryClient, 'app-1', ['staging', 'canary'])
  seedAccountProfileQuery(queryClient, mockConsoleState.userProfile)
  seedCurrentWorkspaceQuery(queryClient)
  seedFeatures(queryClient)
  seedSystemFeatures(queryClient, {
    deployment_edition: edition,
    enable_app_deploy: enableAppDeploy,
  })
  if (edition === 'CLOUD') {
    seedNetworkAccessGroups(queryClient, { groups: [createNetworkAccessGroupFixture()] })
    seedAppNetworkAccessGroup(queryClient, 'app-1')
  }
  queryClient.setQueryData(
    consoleQuery.apps.byAppId.get.queryKey({ input: { params: { app_id: 'app-1' } } }),
    createAppDetailFixture({
      id: 'app-1',
      mode: appMode,
      site: createAppSiteFixture(),
      workflow: appPublished ? { id: 'published-workflow', type: 'workflow' } : null,
      model_config: appPublished ? createAppModelConfigFixture() : null,
      maintainer: 'user-2',
      permission_keys: appPermissionKeys,
    }),
  )
  const queryOptions =
    consoleQuery.enterprise.appDeploy.deploymentService.listAppEnvironments.queryOptions({
      input: {
        params: {
          app_id: 'app-1',
        },
      },
    })
  queryClient.setQueryData(queryOptions.queryKey, {
    data: environments,
    built_in_suspension: builtInSuspension,
  })
  const onUrlUpdate = vi.fn()

  const Wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientTestProvider queryClient={queryClient}>
      <NuqsTestingAdapter searchParams={searchParams} onUrlUpdate={onUrlUpdate}>
        {children}
      </NuqsTestingAdapter>
    </QueryClientTestProvider>
  )

  return {
    ...render(<AccessPoint appId="app-1" />, { wrapper: Wrapper }),
    onUrlUpdate,
  }
}

describe('AccessPoint', () => {
  beforeEach(() => {
    appMode = 'workflow'
    appPublished = false
    appPermissionKeys = [AppACLPermission.AccessPointView]
  })

  it('does not show Access Control on community edition', () => {
    renderAccessPoint({ edition: 'COMMUNITY' })

    expect(
      screen.queryByRole('button', { name: /Access Control|studio\.accessControl\.entryLabel/ }),
    ).not.toBeInTheDocument()
  })

  it('renders Built-in and only in-use environments from the API', () => {
    renderAccessPoint()

    expect(screen.getByRole('heading', { name: 'common.appMenus.accessPoint' })).toBeInTheDocument()
    expect(screen.getByText('No published versions yet')).toBeInTheDocument()
    expect(screen.getAllByRole('tab').map((tab) => tab.textContent)).toEqual([
      'Built-in',
      'Staging',
      'Canary',
    ])
    expect(screen.queryByRole('tab', { name: 'Quality Assurance' })).not.toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Built-in' })).toHaveAttribute('aria-selected', 'true')
  })

  it('persists the selected environment in the URL', async () => {
    const user = userEvent.setup()
    const { onUrlUpdate } = renderAccessPoint()

    await user.click(screen.getByRole('tab', { name: 'Canary' }))

    expect(onUrlUpdate).toHaveBeenCalledWith(
      expect.objectContaining({
        queryString: '?environment=canary',
      }),
    )
  })

  it('associates the selected environment tab with its content when navigating by keyboard', async () => {
    const user = userEvent.setup()
    const { onUrlUpdate } = renderAccessPoint()
    const builtInTab = screen.getByRole('tab', { name: 'Built-in' })
    const builtInPanel = screen.getByRole('tabpanel', { name: 'Built-in' })

    expect(builtInTab).toHaveAttribute('aria-controls', builtInPanel.id)
    await user.tab()
    expect(builtInTab).toHaveFocus()
    await user.keyboard('{ArrowRight}')

    const stagingTab = screen.getByRole('tab', { name: 'Staging' })
    expect(stagingTab).toHaveFocus()
    expect(builtInTab).toHaveAttribute('aria-selected', 'true')
    expect(stagingTab).toHaveAttribute('aria-selected', 'false')
    expect(onUrlUpdate).not.toHaveBeenCalled()
    await user.keyboard('{Enter}')

    const stagingPanel = await screen.findByRole('tabpanel', { name: 'Staging' })
    expect(stagingTab).toHaveFocus()
    expect(stagingTab).toHaveAttribute('aria-selected', 'true')
    expect(stagingTab).toHaveAttribute('aria-controls', stagingPanel.id)
    expect(onUrlUpdate).toHaveBeenCalledWith(
      expect.objectContaining({ queryString: '?environment=staging' }),
    )
  })

  it('clears the access point highlight when switching environment tabs', async () => {
    const user = userEvent.setup()
    const { onUrlUpdate } = renderAccessPoint({
      searchParams: '?environment=canary&accessPoint=serviceApi',
    })

    await user.click(screen.getByRole('tab', { name: 'Staging' }))

    expect(onUrlUpdate).toHaveBeenCalledWith(
      expect.objectContaining({
        queryString: '?environment=staging',
      }),
    )
    expect(await screen.findByText('https://staging.api.example.com/v1')).toBeInTheDocument()
  })

  it('shows the selected deployed environment with Access Point view permission', () => {
    renderAccessPoint({
      searchParams: '?environment=canary',
    })

    expect(screen.getByText('https://canary.api.example.com/v1')).toBeInTheDocument()
    for (const control of screen.getAllByRole('switch'))
      expect(control).toHaveAttribute('aria-disabled', 'true')
  })

  it('falls back to Built-in when the URL targets an unused environment', () => {
    renderAccessPoint({
      searchParams: '?environment=qa&accessPoint=mcp',
    })

    expect(screen.getByRole('tab', { name: 'Built-in' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.queryByRole('tab', { name: 'Quality Assurance' })).not.toBeInTheDocument()
    expect(screen.queryByText('https://canary.api.example.com/v1')).not.toBeInTheDocument()
  })

  it('keeps only built-in Access Point settings when deployment is disabled', async () => {
    const user = userEvent.setup()
    appPublished = true
    appPermissionKeys = [
      AppACLPermission.AccessPointView,
      AppACLPermission.AccessPointManage,
      AppACLPermission.Deploy,
    ]
    renderAccessPoint({ enableAppDeploy: false, searchParams: '?environment=canary' })
    expect(screen.getByRole('region', { name: 'common.appMenus.accessPoint' })).toBeInTheDocument()
    expect(screen.queryByRole('tab')).not.toBeInTheDocument()
    expect(screen.queryByText('https://canary.api.example.com/v1')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /navigation.settings.settings/ }))
    expect(await screen.findByRole('dialog')).not.toHaveTextContent('multiEnvironmentNotice')
  })

  it('shows Built-in suspension without environment tabs for a chat app', async () => {
    appMode = 'chat'
    appPermissionKeys = [AppACLPermission.ViewLayout]
    vi.mocked(globalThis.fetch).mockImplementation(async (input) => {
      const url = input instanceof Request ? input.url : String(input)
      expect(new URL(url).pathname).toBe(
        '/console/api/enterprise/app-deploy/apps/app-1/built-in/suspension',
      )
      return Response.json({ suspension: { suspended: true } })
    })

    renderAccessPoint()

    expect(await screen.findByText('Service in this environment is paused')).toBeInTheDocument()
    expect(screen.queryByRole('tab')).not.toBeInTheDocument()
    expect(screen.queryByRole('tabpanel')).not.toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'common.appMenus.accessPoint' })).toBeInTheDocument()
    expect(screen.queryByText('https://canary.api.example.com/v1')).not.toBeInTheDocument()
  })

  it('hides environment tabs without Access Point view permission', () => {
    appPermissionKeys = []

    renderAccessPoint({
      searchParams: '?environment=canary',
    })

    expect(screen.queryByRole('tab')).not.toBeInTheDocument()
    expect(screen.queryByText('https://canary.api.example.com/v1')).not.toBeInTheDocument()
  })

  it('does not grant Access Point view from management permission', () => {
    appPublished = true
    appPermissionKeys = [AppACLPermission.AccessPointManage]

    renderAccessPoint({ searchParams: '?environment=canary' })

    expect(screen.queryByRole('tab')).not.toBeInTheDocument()
    expect(screen.queryByText('https://canary.api.example.com/v1')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /navigation.settings.settings/ })).toBeEnabled()
  })

  it('does not grant Access Point management from release permission', () => {
    appPermissionKeys = [AppACLPermission.AccessPointView, AppACLPermission.ReleaseAndVersion]

    renderAccessPoint({ searchParams: '?environment=canary' })

    expect(screen.getByText('https://canary.api.example.com/v1')).toBeInTheDocument()
    for (const control of screen.getAllByRole('switch'))
      expect(control).toHaveAttribute('aria-disabled', 'true')
  })

  it.each(['workflow', 'advanced-chat', 'chat', 'agent-chat', 'completion'] as const)(
    'checks published %s apps before applying a policy that excludes the current IP',
    async (mode) => {
      const user = userEvent.setup()
      appMode = mode
      appPublished = true
      appPermissionKeys = [AppACLPermission.AccessPointManage]
      vi.mocked(globalThis.fetch).mockImplementation(async () =>
        Response.json({ allowed: false, client_ip: '203.0.113.42', policy_version: 1 }),
      )
      renderAccessPoint({ edition: 'CLOUD' })
      await user.click(screen.getByRole('button', { name: /Access Control/ }))
      await user.click(screen.getByRole('button', { name: /Internal Network/ }))
      await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled())
      await user.click(screen.getByRole('button', { name: 'Save' }))
      expect(
        await screen.findByRole('alertdialog', { name: 'Save without your own IP?' }),
      ).toBeInTheDocument()
      expect(
        vi
          .mocked(globalThis.fetch)
          .mock.calls.every(([input, init]) => new Request(input, init).method === 'GET'),
      ).toBe(true)
    },
  )

  it('shows paused banner and PAUSED card status while keeping switches interactive for Built-in and deployed environments', () => {
    appMode = 'workflow'
    appPublished = true
    appPermissionKeys = [
      AppACLPermission.AccessPointView,
      AppACLPermission.AccessPointManage,
      AppACLPermission.Deploy,
    ]

    const { unmount } = renderAccessPoint({
      builtInSuspension: { suspended: true, suspended_at: 1_710_000_000 },
    })

    expect(screen.getByText('Service in this environment is paused')).toBeInTheDocument()
    expect(
      screen.getByText(
        'None of the endpoints below are reachable. You can still change the configuration here, and it takes effect when you resume.',
      ),
    ).toBeInTheDocument()
    expect(screen.getAllByText('Paused').length).toBeGreaterThan(0)
    for (const control of screen.getAllByRole('switch'))
      expect(control).not.toHaveAttribute('aria-disabled', 'true')
    unmount()

    renderAccessPoint({
      environments: appEnvironments.map((environment) =>
        environment.id === 'canary' ? { ...environment, suspended_at: 1_710_000_000 } : environment,
      ),
      searchParams: '?environment=canary',
    })

    expect(screen.getByText('Service in this environment is paused')).toBeInTheDocument()
    expect(screen.getAllByText('Paused').length).toBeGreaterThan(0)
    for (const control of screen.getAllByRole('switch'))
      expect(control).not.toHaveAttribute('aria-disabled', 'true')
  })
})
