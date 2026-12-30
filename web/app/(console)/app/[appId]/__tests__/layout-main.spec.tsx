import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import type { ReactElement } from 'react'
import { focusManager, useSuspenseQuery } from '@tanstack/react-query'
import { act, screen, waitFor } from '@testing-library/react'
import { Suspense } from 'react'
import { toast } from '@/app/notifications'
import { createErrorToastCaches } from '@/app/query-error-toast'
import { consoleQuery } from '@/service/console'
import { seedAccountProfileQuery } from '@/test/console/account-profile'
import {
  createConsoleQueryClient,
  renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter,
  seedAppDetail,
} from '@/test/console/query-data'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { AppACLPermission } from '@/utils/permission'
import AppDetailLayout from '../layout-main'

const navigation = createTestNavigation({ url: '/app/app-1/workflow', params: { appId: 'app-1' } })
const renderWithConsoleQuery = createRouterTestRenderer(
  renderWithConsoleQueryWithoutRouter,
  navigation,
)

const mockAppResponse = vi.fn()
let mockIsRbacEnabled = true
let mockDeploymentEdition: 'COMMUNITY' | 'ENTERPRISE' | 'CLOUD' = 'ENTERPRISE'
let permissionsPending = false
let resolvePermissions: (() => void) | undefined

const render = (
  ui: ReactElement,
  {
    cachedAppDetail,
    enableAppDeploy = true,
    queryClient = createConsoleQueryClient(),
    accountProfile = { id: 'user-1' },
    workspacePermissionKeys = [],
  }: {
    cachedAppDetail?: AppDetailWithSite
    enableAppDeploy?: boolean
    queryClient?: QueryClient
    accountProfile?: { id: string } | null
    workspacePermissionKeys?: string[]
  } = {},
) => {
  if (cachedAppDetail) seedAppDetail(queryClient, cachedAppDetail)
  return renderWithConsoleQuery(ui, {
    queryClient,
    currentWorkspace: { id: 'workspace-1' },
    accountProfile,
    workspacePermissionKeys: permissionsPending ? null : workspacePermissionKeys,
    systemFeatures: {
      rbac_enabled: mockIsRbacEnabled,
      enable_app_deploy: enableAppDeploy,
      deployment_edition: mockDeploymentEdition,
    },
  })
}

vi.mock('@/app/notifications', () => ({ toast: { error: vi.fn() } }))

const createAppDetail = (overrides: Partial<AppDetailWithSite> = {}) =>
  createAppDetailFixture({
    id: 'app-1',
    name: 'Demo App',
    mode: 'workflow' as const,
    permission_keys: [AppACLPermission.ViewLayout, AppACLPermission.Monitor],
    workflow: { id: 'workflow-1', type: 'workflow', created_at: 1, updated_at: 1 },
    ...overrides,
  })

const waitForAppContent = async () => {
  await waitFor(() => {
    expect(screen.getByText('App page content')).toBeInTheDocument()
  })
}

describe('AppDetailLayout', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    document.title = ''
    navigation.navigate('/app/app-1/workflow', { params: { appId: 'app-1' } })
    mockIsRbacEnabled = true
    mockDeploymentEdition = 'ENTERPRISE'
    permissionsPending = false
    resolvePermissions = undefined
    mockAppResponse.mockResolvedValue(createAppDetail())
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = input instanceof Request ? input.url : String(input)
      const path = new URL(url).pathname
      if (path.includes('/rbac/')) {
        await new Promise<void>((resolve) => {
          resolvePermissions = resolve
        })
        return Response.json({
          workspace: { permission_keys: [] },
          app: { default_permission_keys: [], overrides: [] },
          dataset: { default_permission_keys: [], overrides: [] },
        })
      }
      if (path.endsWith('/account/profile')) return new Promise<Response>(() => {})
      if (!/\/apps\/(?:app-[12]|locked-app)$/.test(path))
        throw new Error(`Unexpected request: ${url}`)
      const response = await mockAppResponse(url)
      return response instanceof Response ? response : Response.json(response)
    })
  })

  it('shows the quota lock after loading and restores the open editor when focus returns', async () => {
    navigation.navigate('/app/locked-app/workflow', { params: { appId: 'locked-app' } })
    mockAppResponse.mockResolvedValue(
      createAppDetail({
        id: 'locked-app',
        permission_keys: [AppACLPermission.ViewLayout, AppACLPermission.ImportExportDSL],
      }),
    )

    const { queryClient } = render(
      <AppDetailLayout appId="locked-app">
        <div>Workflow editor</div>
      </AppDetailLayout>,
    )
    expect(await screen.findByText('Workflow editor')).toBeVisible()
    mockAppResponse.mockImplementation(async () =>
      Response.json({ code: 'app_disabled', status: 403 }, { status: 403 }),
    )
    await act(async () => {
      await queryClient.invalidateQueries({
        queryKey: consoleQuery.apps.byAppId.get.queryKey({
          input: { params: { app_id: 'locked-app' } },
        }),
      })
    })

    expect(
      await screen.findByRole('heading', { name: 'app.studio.planLocked.title' }),
    ).toBeVisible()
    expect(screen.getByRole('button', { name: 'common.operation.export' })).toBeVisible()
    expect(
      screen.getByRole('link', { name: 'app.studio.planLocked.backToStudio' }),
    ).toHaveAttribute('href', '/apps')
    expect(screen.queryByText('Workflow editor')).not.toBeInTheDocument()

    mockAppResponse.mockResolvedValue(createAppDetail({ id: 'locked-app' }))
    onTestFinished(() => focusManager.setFocused(undefined))
    act(() => {
      focusManager.setFocused(false)
      focusManager.setFocused(true)
    })
    expect(await screen.findByText('Workflow editor')).toBeVisible()
    expect(
      screen.queryByRole('heading', { name: 'app.studio.planLocked.title' }),
    ).not.toBeInTheDocument()
  })

  // spec: app-availability/open-a-quota-locked-app-from-global-search
  it('shows only the locked view when detail loading starts on the search origin', async () => {
    window.history.replaceState({}, '', '/apps')
    navigation.navigate('/app/locked-app/workflow', { params: { appId: 'locked-app' } })
    mockAppResponse.mockResolvedValue(
      Response.json(
        { code: 'app_disabled', message: 'App disabled by quota.', status: 403 },
        { status: 403 },
      ),
    )

    render(<AppDetailLayout appId="locked-app">Workflow editor</AppDetailLayout>, {
      queryClient: createConsoleQueryClient({ caches: createErrorToastCaches() }),
    })

    expect(
      await screen.findByRole('heading', { name: 'app.studio.planLocked.title' }),
    ).toBeVisible()
    expect(toast.error).not.toHaveBeenCalled()
  })

  // spec: app-availability/show-a-restricted-console-page-on-quota-lock
  it.each([
    { label: 'matching', metadataId: 'locked-app', showResource: true },
    { label: 'mismatched', metadataId: 'another-app', showResource: false },
    { label: 'missing', metadataId: undefined, showResource: false },
  ])(
    'renders a locked direct link with $label detail metadata',
    async ({ metadataId, showResource }) => {
      navigation.navigate('/app/locked-app/workflow', { params: { appId: 'locked-app' } })
      mockAppResponse.mockResolvedValue(
        Response.json(
          {
            code: 'app_disabled',
            message: 'App disabled by quota.',
            status: 403,
            details: metadataId && {
              id: metadataId,
              name: 'Locked Demo App',
              icon_type: 'emoji',
              icon: '📚',
            },
          },
          { status: 403 },
        ),
      )

      render(
        <AppDetailLayout appId="locked-app">
          <div>Workflow editor</div>
        </AppDetailLayout>,
      )

      expect(
        await screen.findByRole('heading', { name: 'app.studio.planLocked.title' }),
      ).toBeVisible()
      expect(Boolean(screen.queryByText('Locked Demo App'))).toBe(showResource)
      expect(Boolean(screen.queryByText('📚'))).toBe(showResource)
      expect(document.title.includes('Locked Demo App')).toBe(showResource)
      expect(
        screen.queryByRole('button', { name: 'common.operation.export' }),
      ).not.toBeInTheDocument()
      expect(screen.queryByText('Workflow editor')).not.toBeInTheDocument()
      expect(navigation.router.replace).not.toHaveBeenCalled()
    },
  )

  it('shares the app detail request with the overview observer', async () => {
    navigation.navigate('/app/app-1/overview')
    function OverviewConsumer() {
      const { data } = useSuspenseQuery(
        consoleQuery.apps.byAppId.get.queryOptions({
          input: { params: { app_id: 'app-1' } },
        }),
      )
      return <div>{data.name} statistics</div>
    }
    render(
      <AppDetailLayout appId="app-1">
        <Suspense fallback={<div>Loading overview</div>}>
          <OverviewConsumer />
        </Suspense>
      </AppDetailLayout>,
    )
    expect(await screen.findByText('Demo App statistics')).toBeInTheDocument()
    expect(mockAppResponse).toHaveBeenCalledTimes(1)
    expect(screen.queryByText('Loading overview')).not.toBeInTheDocument()
  })

  it('hides the previous app while loading another app', async () => {
    const { rerender } = render(
      <AppDetailLayout appId="app-1">
        <div>First app content</div>
      </AppDetailLayout>,
    )
    await screen.findByText('First app content')
    let resolveRequest!: (response: AppDetailWithSite) => void
    mockAppResponse.mockImplementation(
      () =>
        new Promise<AppDetailWithSite>((resolve) => {
          resolveRequest = resolve
        }),
    )
    act(() => navigation.navigate('/app/app-2/workflow', { params: { appId: 'app-2' } }))
    rerender(
      <AppDetailLayout appId="app-2">
        <div>Second app content</div>
      </AppDetailLayout>,
    )
    expect(screen.queryByText('First app content')).not.toBeInTheDocument()
    expect(screen.queryByText('Second app content')).not.toBeInTheDocument()
    await waitFor(() =>
      expect(mockAppResponse).toHaveBeenCalledWith(expect.stringMatching(/\/apps\/app-2$/)),
    )
    await act(async () => {
      resolveRequest(createAppDetail({ id: 'app-2' }))
    })
    expect(await screen.findByText('Second app content')).toBeInTheDocument()
  })

  describe('Document title', () => {
    it.each([
      ['/app/app-1/workflow', 'common.appMenus.promptEng', 'workflow'],
      ['/app/app-1/configuration', 'common.appMenus.promptEng', 'chat'],
      ['/app/app-1/access-point', 'common.appMenus.accessPoint', 'workflow'],
      ['/app/app-1/deploy', 'common.appMenus.deploy', 'workflow'],
      ['/app/app-1/deploy/', 'common.appMenus.deploy', 'workflow'],
      ['/app/app-1/evaluation', 'evaluation.title', 'workflow'],
      ['/app/app-1/logs', 'common.appMenus.logs', 'workflow'],
      ['/app/app-1/annotations', 'common.appMenus.annotations', 'chat'],
      ['/app/app-1/overview', 'common.appMenus.overview', 'workflow'],
      ['/app/app-1/access-config', 'navigation.settings.resourceAccess', 'workflow'],
    ] as const)('identifies the current detail page for %s', async (pathname, pageTitle, mode) => {
      navigation.navigate(pathname)
      mockAppResponse.mockResolvedValue(
        createAppDetail({
          mode,
          permission_keys: Object.values(AppACLPermission),
        }),
      )

      render(
        <AppDetailLayout appId="app-1">
          <div>App page content</div>
        </AppDetailLayout>,
      )

      await waitFor(() => {
        expect(document.title).toBe(`${pageTitle} · Demo App - Dify`)
      })
    })

    it('updates after a directly loaded app is renamed in the query cache', async () => {
      const { queryClient } = render(
        <AppDetailLayout appId="app-1">
          <div>App page content</div>
        </AppDetailLayout>,
      )

      await waitFor(() => {
        expect(document.title).toBe('common.appMenus.promptEng · Demo App - Dify')
      })

      act(() => {
        queryClient.setQueryData(
          consoleQuery.apps.byAppId.get.queryKey({ input: { params: { app_id: 'app-1' } } }),
          createAppDetail({ name: 'Renamed App' }),
        )
      })

      await waitFor(() => {
        expect(document.title).toBe('common.appMenus.promptEng · Renamed App - Dify')
      })
      expect(mockAppResponse).toHaveBeenCalled()
    })
  })

  it('redirects a deleted app after the generated transport returns not found', async () => {
    mockAppResponse.mockImplementation(async () =>
      Response.json({ message: 'App not found' }, { status: 404 }),
    )

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitFor(() => expect(navigation.router.replace).toHaveBeenCalledWith('/apps'))
    expect(screen.queryByText('App page content')).not.toBeInTheDocument()
  })

  it('should keep app detail data when navigating between pages in the same app', async () => {
    const { rerender } = render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )
    await waitForAppContent()
    expect(mockAppResponse).toHaveBeenCalledWith(expect.stringMatching(/\/apps\/app-1$/))

    act(() => navigation.navigate('/app/app-1/overview'))
    rerender(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    expect(screen.getByText('App page content')).toBeInTheDocument()
    expect(mockAppResponse).toHaveBeenCalledTimes(1)
  })

  it('renders cached app detail content on the first render without a loading frame', () => {
    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
      { cachedAppDetail: createAppDetail() },
    )

    expect(screen.getByText('App page content')).toBeInTheDocument()
    expect(navigation.router.replace).not.toHaveBeenCalled()
  })

  it('should render app detail content without owning the main skip target', async () => {
    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitForAppContent()

    expect(screen.queryByRole('main')).not.toBeInTheDocument()
  })

  it('should redirect restricted app pages before exposing app detail content', async () => {
    navigation.navigate('/app/app-1/logs')
    mockAppResponse.mockResolvedValue(
      createAppDetail({ permission_keys: [AppACLPermission.ViewLayout] }),
    )

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/app/app-1/workflow')
    })
    expect(screen.queryByText('App page content')).not.toBeInTheDocument()
  })

  it('should redirect logs pages when log and annotation access is missing', async () => {
    navigation.navigate('/app/app-1/logs')
    mockAppResponse.mockResolvedValue(
      createAppDetail({ permission_keys: [AppACLPermission.Monitor] }),
    )

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/app/app-1/overview')
    })
    expect(screen.queryByText('App page content')).not.toBeInTheDocument()
  })

  it('should allow users with log and annotation access to open logs directly', async () => {
    navigation.navigate('/app/app-1/logs')
    mockAppResponse.mockResolvedValue(
      createAppDetail({ permission_keys: [AppACLPermission.LogAndAnnotation] }),
    )

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitForAppContent()

    expect(navigation.router.replace).not.toHaveBeenCalled()
  })

  it('should allow users with Access Point view permission to open the page directly', async () => {
    navigation.navigate('/app/app-1/access-point')
    mockAppResponse.mockResolvedValue(
      createAppDetail({ permission_keys: [AppACLPermission.AccessPointView] }),
    )

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitForAppContent()

    expect(navigation.router.replace).not.toHaveBeenCalled()
  })

  it('should redirect access point pages when view permission is missing', async () => {
    navigation.navigate('/app/app-1/access-point')
    mockAppResponse.mockResolvedValue(createAppDetail({ permission_keys: [] }))

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/apps')
    })
    expect(screen.queryByText('App page content')).not.toBeInTheDocument()
  })

  it('should keep cached Access Point content hidden while redirecting without view permission', async () => {
    navigation.navigate('/app/app-1/access-point')

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
      { cachedAppDetail: createAppDetail({ permission_keys: [] }) },
    )

    expect(screen.queryByText('App page content')).not.toBeInTheDocument()
    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/apps')
    })
  })

  it('should redirect deploy pages when app deploy ACL permission is missing', async () => {
    navigation.navigate('/app/app-1/deploy')
    mockAppResponse.mockResolvedValue(
      createAppDetail({ permission_keys: [AppACLPermission.ViewLayout] }),
    )

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/app/app-1/workflow')
    })
    expect(screen.queryByText('App page content')).not.toBeInTheDocument()
  })

  it('falls back to Access Point when deployment is disabled despite deploy permission', async () => {
    navigation.navigate('/app/app-1/deploy/')
    render(<AppDetailLayout appId="app-1">App page content</AppDetailLayout>, {
      enableAppDeploy: false,
      cachedAppDetail: createAppDetail({
        permission_keys: [AppACLPermission.Deploy, AppACLPermission.AccessPointView],
      }),
    })
    await waitFor(() =>
      expect(navigation.router.replace).toHaveBeenCalledWith('/app/app-1/access-point'),
    )
    expect(screen.queryByText('App page content')).not.toBeInTheDocument()
  })

  it('should allow users with app deploy ACL permission to open deploy directly', async () => {
    navigation.navigate('/app/app-1/deploy')
    mockAppResponse.mockResolvedValue(
      createAppDetail({ permission_keys: [AppACLPermission.Deploy] }),
    )

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitForAppContent()

    expect(navigation.router.replace).not.toHaveBeenCalled()
  })

  it('should allow users with layout access to open workflow pages directly', async () => {
    navigation.navigate('/app/app-1/workflow')

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitForAppContent()

    expect(navigation.router.replace).not.toHaveBeenCalled()
  })

  it('allows layout viewers to open evaluation for a published workflow', async () => {
    navigation.navigate('/app/app-1/evaluation')
    mockAppResponse.mockResolvedValue(
      createAppDetail({ permission_keys: [AppACLPermission.ViewLayout] }),
    )

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitForAppContent()
    expect(navigation.router.replace).not.toHaveBeenCalled()
  })

  it('allows layout viewers to preview evaluation for an unpublished workflow', async () => {
    navigation.navigate('/app/app-1/evaluation')
    mockAppResponse.mockResolvedValue(
      createAppDetail({ permission_keys: [AppACLPermission.ViewLayout], workflow: null }),
    )

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitForAppContent()
    expect(navigation.router.replace).not.toHaveBeenCalled()
  })

  it('redirects evaluation when layout view permission is missing', async () => {
    navigation.navigate('/app/app-1/evaluation')
    mockAppResponse.mockResolvedValue(
      createAppDetail({ permission_keys: [AppACLPermission.Monitor] }),
    )

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitFor(() =>
      expect(navigation.router.replace).toHaveBeenCalledWith('/app/app-1/overview'),
    )
    expect(screen.queryByText('App page content')).not.toBeInTheDocument()
  })

  it('should redirect workflow pages when layout access is missing', async () => {
    navigation.navigate('/app/app-1/workflow')
    mockAppResponse.mockResolvedValue(createAppDetail({ permission_keys: [] }))

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/apps')
    })
    expect(screen.queryByText('App page content')).not.toBeInTheDocument()
  })

  it('should redirect overview pages when monitor access is missing', async () => {
    navigation.navigate('/app/app-1/overview')
    mockAppResponse.mockResolvedValue(
      createAppDetail({ permission_keys: [AppACLPermission.ViewLayout] }),
    )

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/app/app-1/workflow')
    })
    expect(screen.queryByText('App page content')).not.toBeInTheDocument()
  })

  it('should wait for workspace permission keys before redirecting restricted pages', async () => {
    permissionsPending = true
    navigation.navigate('/app/app-1/overview')
    mockAppResponse.mockResolvedValue(
      createAppDetail({ permission_keys: [AppACLPermission.ViewLayout] }),
    )

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitFor(() => {
      expect(mockAppResponse).toHaveBeenCalled()
    })
    expect(navigation.router.replace).not.toHaveBeenCalled()
    expect(screen.queryByText('App page content')).not.toBeInTheDocument()

    await waitFor(() => expect(resolvePermissions).toBeDefined())
    await act(async () => {
      resolvePermissions!()
    })

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/app/app-1/workflow')
    })
  })

  it('should wait for the account profile before redirecting an app maintainer', async () => {
    navigation.navigate('/app/app-1/overview')
    const queryClient = createConsoleQueryClient()

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
      {
        queryClient,
        cachedAppDetail: createAppDetail({ maintainer: 'user-1', permission_keys: [] }),
        accountProfile: null,
        workspacePermissionKeys: ['app.create_and_management'],
      },
    )

    expect(navigation.router.replace).not.toHaveBeenCalled()
    expect(screen.queryByText('App page content')).not.toBeInTheDocument()

    act(() => {
      seedAccountProfileQuery(queryClient, { id: 'user-1' })
    })

    await waitForAppContent()
    expect(navigation.router.replace).not.toHaveBeenCalled()
  })

  it('should allow users with monitor access to open overview directly', async () => {
    navigation.navigate('/app/app-1/overview')
    mockAppResponse.mockResolvedValue(
      createAppDetail({ permission_keys: [AppACLPermission.Monitor] }),
    )

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitForAppContent()

    expect(navigation.router.replace).not.toHaveBeenCalled()
  })

  it('should redirect access config pages when access config access is missing', async () => {
    navigation.navigate('/app/app-1/access-config')
    mockAppResponse.mockResolvedValue(
      createAppDetail({ permission_keys: [AppACLPermission.ViewLayout] }),
    )

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/app/app-1/workflow')
    })
    expect(screen.queryByText('App page content')).not.toBeInTheDocument()
  })

  it('should allow users with access config access to open access config directly', async () => {
    navigation.navigate('/app/app-1/access-config')
    mockAppResponse.mockResolvedValue(
      createAppDetail({ permission_keys: [AppACLPermission.AccessConfig] }),
    )

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitForAppContent()

    expect(navigation.router.replace).not.toHaveBeenCalled()
  })

  it('should redirect Agent app access config URLs to the Agent configure page', async () => {
    navigation.navigate('/app/app-1/access-config')
    mockAppResponse.mockResolvedValue(
      createAppDetail({
        mode: 'agent' as const,
        bound_agent_id: 'agent-1',
        permission_keys: [AppACLPermission.AccessConfig],
      }),
    )

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/agents/agent-1/configure')
    })
    expect(screen.queryByText('App page content')).not.toBeInTheDocument()
  })

  it('should keep Agent app access config content hidden while redirecting cached app data', async () => {
    navigation.navigate('/app/app-1/access-config')

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
      {
        cachedAppDetail: createAppDetail({
          mode: 'agent' as const,
          bound_agent_id: 'agent-1',
          permission_keys: [AppACLPermission.AccessConfig],
        }),
      },
    )

    expect(screen.queryByText('App page content')).not.toBeInTheDocument()
    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/agents/agent-1/configure')
    })
  })

  it('should redirect access config pages when RBAC is disabled', async () => {
    mockIsRbacEnabled = false
    navigation.navigate('/app/app-1/access-config')
    mockAppResponse.mockResolvedValue(
      createAppDetail({
        permission_keys: [AppACLPermission.AccessConfig, AppACLPermission.AccessPointView],
      }),
    )

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/app/app-1/access-point')
    })
    expect(screen.queryByText('App page content')).not.toBeInTheDocument()
  })

  it('should redirect access config pages on Cloud even when RBAC is enabled', async () => {
    mockDeploymentEdition = 'CLOUD'
    navigation.navigate('/app/app-1/access-config')
    mockAppResponse.mockResolvedValue(
      createAppDetail({
        permission_keys: [AppACLPermission.AccessConfig, AppACLPermission.AccessPointView],
      }),
    )

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/app/app-1/access-point')
    })
    expect(screen.queryByText('App page content')).not.toBeInTheDocument()
  })

  it('should redirect annotation pages when log and annotation access is missing', async () => {
    navigation.navigate('/app/app-1/annotations')
    mockAppResponse.mockResolvedValue(
      createAppDetail({
        mode: 'chat' as const,
        permission_keys: [AppACLPermission.Monitor],
      }),
    )

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/app/app-1/overview')
    })
    expect(screen.queryByText('App page content')).not.toBeInTheDocument()
  })

  it('should allow users with log and annotation access to open annotations directly', async () => {
    navigation.navigate('/app/app-1/annotations')
    mockAppResponse.mockResolvedValue(
      createAppDetail({
        mode: 'chat' as const,
        permission_keys: [AppACLPermission.LogAndAnnotation],
      }),
    )

    render(
      <AppDetailLayout appId="app-1">
        <div>App page content</div>
      </AppDetailLayout>,
    )

    await waitForAppContent()

    expect(navigation.router.replace).not.toHaveBeenCalled()
  })

  it.each([
    ['agent-1', '/agents/agent-1/access'],
    [null, '/agents'],
  ])(
    'redirects legacy Agent access-point URLs to the Agent owner (%s)',
    async (boundAgentId, target) => {
      navigation.navigate('/app/app-1/access-point')
      mockAppResponse.mockResolvedValue(
        createAppDetail({
          mode: 'agent',
          bound_agent_id: boundAgentId,
          permission_keys: [AppACLPermission.AccessPointView],
        }),
      )
      render(
        <AppDetailLayout appId="app-1">
          <div>App page content</div>
        </AppDetailLayout>,
      )
      await waitFor(() => expect(navigation.router.replace).toHaveBeenCalledWith(target))
      expect(screen.queryByText('App page content')).not.toBeInTheDocument()
    },
  )
})
