import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { getInitialChatLogListQueryOptions } from '@/app/components/app/log/list-query'
import { getInitialOverviewPeriodQuery } from '@/app/components/app/overview/app-chart-utils'
import { getOverviewChartQueryOptions } from '@/app/components/app/overview/chart-queries'
import { APP_PAGE_LIMIT } from '@/config'
import { DEFAULT_FOCUS_INTENT_DELAY_MS } from '@/hooks/use-prefetch-on-intent'
import { consoleQuery } from '@/service/console'
import { seedAccountProfileQuery } from '@/test/console/account-profile'
import { TEST_APP_ID } from '@/test/console/ids'
import { seedFeatures, seedSystemFeatures } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { seedWorkspacePermissionsQuery } from '@/test/console/workspace-permissions'
import { installFakeApi, route } from '@/test/fake-api'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createTestNavigation } from '@/test/navigation'
import { createTestQueryClient } from '@/test/query-client'
import { AppACLPermission } from '@/utils/permission'
import AppDetailSection from '../app-detail-section'

async function renderSection({
  mode = 'chat',
  permissions = [],
  appDeployEnabled = false,
  rbacEnabled = true,
  deploymentEdition = 'ENTERPRISE',
  evaluation = 'unavailable',
  publishedWorkflow = false,
}: {
  mode?: AppDetailWithSite['mode']
  permissions?: string[]
  appDeployEnabled?: boolean
  rbacEnabled?: boolean
  deploymentEdition?: 'COMMUNITY' | 'ENTERPRISE' | 'CLOUD'
  evaluation?: 'enabled' | 'upgrade' | 'unavailable'
  publishedWorkflow?: boolean
} = {}) {
  const queryClient = createTestQueryClient()
  seedAccountProfileQuery(queryClient, { id: 'user-1' })
  seedSystemFeatures(queryClient, {
    enable_app_deploy: appDeployEnabled,
    rbac_enabled: rbacEnabled,
    deployment_edition: deploymentEdition,
  })
  seedFeatures(queryClient, {
    evaluation_enabled: evaluation === 'enabled',
    evaluation_upgrade_available: evaluation === 'upgrade',
  })
  seedWorkspacePermissionsQuery(queryClient)
  queryClient.setQueryData(
    consoleQuery.apps.byAppId.get.queryKey({ input: { params: { app_id: 'app-1' } } }),
    createAppDetailFixture({
      id: 'app-1',
      name: 'Test App',
      mode,
      permission_keys: permissions,
      workflow: publishedWorkflow ? { id: 'workflow-1', type: 'workflow' } : null,
    }),
  )
  const { NavigationProvider } = createTestNavigation({
    url: '/app/app-1/logs',
  })
  return render(
    <NavigationProvider>
      <QueryClientTestProvider queryClient={queryClient}>
        <AppDetailSection />
      </QueryClientTestProvider>
    </NavigationProvider>,
  )
}

async function renderPrefetchSection({
  mode,
  url,
  permissions,
  workflow = null,
  evaluationEnabled = false,
}: {
  mode: AppDetailWithSite['mode']
  url: string
  permissions: string[]
  workflow?: AppDetailWithSite['workflow']
  evaluationEnabled?: boolean
}) {
  const queryClient = createTestQueryClient()
  seedAccountProfileQuery(queryClient, { id: 'user-1', timezone: 'Asia/Shanghai' })
  seedSystemFeatures(queryClient, {
    deployment_edition: 'COMMUNITY',
    rbac_enabled: true,
  })
  seedFeatures(queryClient, {
    evaluation_enabled: evaluationEnabled,
    evaluation_upgrade_available: false,
  })
  seedWorkspacePermissionsQuery(queryClient)
  queryClient.setQueryData(
    consoleQuery.apps.byAppId.get.queryKey({ input: { params: { app_id: TEST_APP_ID } } }),
    createAppDetailFixture({
      id: TEST_APP_ID,
      name: mode === 'workflow' ? 'Workflow App' : 'Prefetch App',
      mode,
      workflow,
      permission_keys: permissions,
    }),
  )

  const { NavigationProvider } = createTestNavigation({ url })
  const screen = await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <AppDetailSection />
    </QueryClientTestProvider>,
    { wrapper: NavigationProvider },
  )
  return { screen, queryClient }
}

describe('AppDetailSection', () => {
  it('exposes every permitted chat destination in keyboard order', async () => {
    const screen = await renderSection({
      permissions: [
        AppACLPermission.ViewLayout,
        AppACLPermission.AccessPointView,
        AppACLPermission.LogAndAnnotation,
        AppACLPermission.Monitor,
        AppACLPermission.AccessConfig,
        AppACLPermission.Delete,
      ],
    })
    const destinations = [
      ['common.appMenus.promptEng', '/app/app-1/configuration'],
      ['common.appMenus.accessPoint', '/app/app-1/access-point'],
      ['common.appMenus.logs', '/app/app-1/logs'],
      ['common.appMenus.annotations', '/app/app-1/annotations'],
      ['common.appMenus.overview', '/app/app-1/overview'],
      ['navigation.settings.resourceAccess', '/app/app-1/access-config'],
    ] as const

    const actions = screen.getByRole('button', { name: /common\.operation\.moreActionsFor/ })
    await userEvent.click(actions)
    await expect
      .element(screen.getByRole('menuitem', { name: 'common.operation.delete' }))
      .toBeVisible()
    await userEvent.keyboard('{Escape}')
    await expect.element(actions).toHaveFocus()

    for (const [name, href] of destinations)
      await expect.element(screen.getByRole('link', { name })).toHaveAttribute('href', href)

    for (const [name] of destinations) {
      await userEvent.tab()
      await expect.element(screen.getByRole('link', { name })).toHaveFocus()
    }
  })

  const workflowPermissions = [
    AppACLPermission.ViewLayout,
    AppACLPermission.Deploy,
    AppACLPermission.LogAndAnnotation,
  ]

  it('hides Deploy when RBAC grants deployment but Enterprise does not advertise it', async () => {
    const screen = await renderSection({ mode: 'workflow', permissions: workflowPermissions })
    await expect
      .element(screen.getByRole('link', { name: 'common.appMenus.promptEng' }))
      .toBeVisible()
    await expect
      .element(screen.getByRole('link', { name: 'common.appMenus.deploy' }))
      .not.toBeInTheDocument()
  })

  it('uses workflow routes while omitting unsupported annotations', async () => {
    const screen = await renderSection({
      mode: 'workflow',
      appDeployEnabled: true,
      permissions: workflowPermissions,
    })

    await expect
      .element(screen.getByRole('link', { name: 'common.appMenus.promptEng' }))
      .toHaveAttribute('href', '/app/app-1/workflow')
    await expect
      .element(screen.getByRole('link', { name: 'common.appMenus.deploy' }))
      .toHaveAttribute('href', '/app/app-1/deploy')
    await expect
      .element(screen.getByRole('link', { name: 'common.appMenus.logs' }))
      .toHaveAttribute('href', '/app/app-1/logs')
    await expect
      .element(screen.getByRole('link', { name: 'common.appMenus.annotations' }))
      .not.toBeInTheDocument()
  })

  it('does not grant destinations from an unrelated permission or app mode', async () => {
    const screen = await renderSection({
      mode: 'agent',
      appDeployEnabled: true,
      permissions: [AppACLPermission.Deploy, AppACLPermission.AccessConfig],
    })

    await expect
      .element(screen.getByRole('link', { name: 'common.appMenus.deploy' }))
      .not.toBeInTheDocument()
    await expect
      .element(screen.getByRole('link', { name: 'navigation.settings.resourceAccess' }))
      .not.toBeInTheDocument()
  })

  it('hides resource access when RBAC is disabled', async () => {
    const screen = await renderSection({
      permissions: [AppACLPermission.AccessConfig],
      rbacEnabled: false,
    })

    await expect
      .element(screen.getByRole('link', { name: 'navigation.settings.resourceAccess' }))
      .not.toBeInTheDocument()
  })

  it('hides resource access on Cloud even when RBAC is enabled', async () => {
    const screen = await renderSection({
      permissions: [AppACLPermission.AccessConfig],
      rbacEnabled: true,
      deploymentEdition: 'CLOUD',
    })

    await expect
      .element(screen.getByRole('link', { name: 'navigation.settings.resourceAccess' }))
      .not.toBeInTheDocument()
  })

  it('links to evaluation for a published workflow with layout view permission', async () => {
    const screen = await renderSection({
      mode: 'workflow',
      permissions: [AppACLPermission.ViewLayout],
      evaluation: 'enabled',
      publishedWorkflow: true,
    })

    await expect
      .element(screen.getByRole('link', { name: 'evaluation.title' }))
      .toHaveAttribute('href', '/app/app-1/evaluation')
  })

  it('links to evaluation before the workflow is published so it can preview the page', async () => {
    const screen = await renderSection({
      mode: 'workflow',
      permissions: [AppACLPermission.ViewLayout],
      evaluation: 'enabled',
    })

    await expect
      .element(screen.getByRole('link', { name: 'evaluation.title' }))
      .toHaveAttribute('href', '/app/app-1/evaluation')
    await expect
      .element(screen.getByRole('button', { name: 'evaluation.title' }))
      .not.toBeInTheDocument()
  })

  it('links evaluation when the workspace can upgrade into it so it can preview the page', async () => {
    const screen = await renderSection({
      mode: 'workflow',
      permissions: [AppACLPermission.ViewLayout],
      evaluation: 'upgrade',
      publishedWorkflow: true,
    })

    await expect
      .element(screen.getByRole('link', { name: 'evaluation.title' }))
      .toHaveAttribute('href', '/app/app-1/evaluation')
  })

  it('omits evaluation for non-workflow apps', async () => {
    const screen = await renderSection({
      mode: 'advanced-chat',
      permissions: [AppACLPermission.ViewLayout],
      evaluation: 'enabled',
      publishedWorkflow: true,
    })

    await expect.element(screen.getByText('evaluation.title')).not.toBeInTheDocument()
  })

  it('omits evaluation when the workspace cannot use or upgrade into it', async () => {
    const screen = await renderSection({
      mode: 'workflow',
      permissions: [AppACLPermission.ViewLayout],
      publishedWorkflow: true,
    })

    await expect.element(screen.getByText('evaluation.title')).not.toBeInTheDocument()
  })

  describe('Intent prefetching', () => {
    it('prefetches target tab queries on sustained hover and skips active tabs, fast sweeps, and fresh cache hits', async () => {
      vi.setSystemTime(new Date('2026-12-02T10:00:00Z'))
      try {
        const fake = installFakeApi({
          console: {
            apps: {
              byAppId: {
                chatConversations: {
                  get: () => ({
                    data: [],
                    page: 1,
                    limit: APP_PAGE_LIMIT,
                    total: 0,
                    has_more: false,
                  }),
                },
                annotations: {
                  count: { get: () => ({ count: 2 }) },
                  get: () => ({
                    data: [],
                    page: 1,
                    limit: APP_PAGE_LIMIT,
                    total: 0,
                    has_more: false,
                  }),
                },
                annotationSetting: {
                  get: () => ({ id: 'setting-1', enabled: false, score_threshold: 0.5 }),
                },
                server: {
                  get: () => ({
                    id: 'server-1',
                    server_code: 'code-1',
                    name: 'MCP',
                    description: '',
                    parameters: {},
                    status: 'inactive' as const,
                  }),
                },
                trace: {
                  get: () => ({ enabled: false, tracing_provider: null }),
                },
                statistics: {
                  averageSessionInteractions: { get: () => ({ data: [] }) },
                  dailyConversations: { get: () => ({ data: [] }) },
                  dailyEndUsers: { get: () => ({ data: [] }) },
                  dailyMessages: { get: () => ({ data: [] }) },
                  tokenCosts: { get: () => ({ data: [] }) },
                  tokensPerSecond: { get: () => ({ data: [] }) },
                  userSatisfactionRate: { get: () => ({ data: [] }) },
                },
              },
            },
          },
        })
        onTestFinished(fake)

        const { screen, queryClient } = await renderPrefetchSection({
          mode: 'chat',
          url: `/app/${TEST_APP_ID}/access-config`,
          permissions: [
            AppACLPermission.ViewLayout,
            AppACLPermission.AccessPointView,
            AppACLPermission.LogAndAnnotation,
            AppACLPermission.Monitor,
            AppACLPermission.TracingConfig,
            AppACLPermission.AccessConfig,
          ],
        })

        const overviewLink = screen.getByRole('link', { name: 'common.appMenus.overview' })
        const logsLink = screen.getByRole('link', { name: 'common.appMenus.logs' })
        const annotationsLink = screen.getByRole('link', { name: 'common.appMenus.annotations' })
        const accessPointLink = screen.getByRole('link', { name: 'common.appMenus.accessPoint' })
        const accessConfigLink = screen.getByRole('link', {
          name: 'navigation.settings.resourceAccess',
        })

        // Fast sweep triggers 0 prefetch requests.
        overviewLink.element().dispatchEvent(new PointerEvent('pointerenter', { bubbles: true }))
        overviewLink.element().dispatchEvent(new PointerEvent('pointerleave', { bubbles: true }))
        await new Promise((resolve) => setTimeout(resolve, 180))
        expect(fake.console.apps.byAppId.trace.get).not.toHaveBeenCalled()
        expect(fake.console.apps.byAppId.statistics.dailyMessages.get).not.toHaveBeenCalled()

        // Active tab does not prefetch when hovered.
        await userEvent.hover(accessConfigLink)
        await new Promise((resolve) => setTimeout(resolve, 180))

        // Hover Logs populates initial chat log list + annotations count keys verbatim.
        await userEvent.hover(logsLink)
        await expect
          .poll(() => fake.console.apps.byAppId.chatConversations.get.mock.calls.length)
          .toBe(1)
        const expectedLogsKey = getInitialChatLogListQueryOptions({
          appId: TEST_APP_ID,
          planState: 'unrestricted',
          timezone: 'Asia/Shanghai',
        }).queryKey
        const expectedAnnotationsCountKey =
          consoleQuery.apps.byAppId.annotations.count.get.queryKey({
            input: { params: { app_id: TEST_APP_ID } },
          })
        await expect
          .poll(() => queryClient.getQueryData(expectedLogsKey))
          .toMatchObject({ data: [] })
        await expect
          .poll(() => queryClient.getQueryData(expectedAnnotationsCountKey))
          .toEqual({ count: 2 })

        // Repeat hover on Logs within staleTime triggers 0 extra network calls.
        await userEvent.hover(accessConfigLink)
        await userEvent.hover(logsLink)
        await new Promise((resolve) => setTimeout(resolve, 180))
        expect(fake.console.apps.byAppId.chatConversations.get).toHaveBeenCalledTimes(1)

        // Hover Annotations populates list + setting keys verbatim.
        await userEvent.hover(annotationsLink)
        const expectedAnnotationsKey = consoleQuery.apps.byAppId.annotations.get.queryKey({
          input: {
            params: { app_id: TEST_APP_ID },
            query: { page: 1, limit: APP_PAGE_LIMIT, keyword: '' },
          },
        })
        const expectedAnnotationSettingKey =
          consoleQuery.apps.byAppId.annotationSetting.get.queryKey({
            input: { params: { app_id: TEST_APP_ID } },
          })
        await expect
          .poll(() => queryClient.getQueryData(expectedAnnotationsKey))
          .toMatchObject({ data: [] })
        await expect
          .poll(() => queryClient.getQueryData(expectedAnnotationSettingKey))
          .toMatchObject({ id: 'setting-1' })

        // Hover Access Point populates MCP server detail key.
        await userEvent.hover(accessPointLink)
        const expectedServerKey = consoleQuery.apps.byAppId.server.get.queryKey({
          input: { params: { app_id: TEST_APP_ID } },
        })
        await expect
          .poll(() => queryClient.getQueryData(expectedServerKey))
          .toMatchObject({ id: 'server-1' })

        // Hover Overview populates every chart key plus tracing config key.
        await userEvent.hover(overviewLink)
        const periodQuery = getInitialOverviewPeriodQuery('COMMUNITY')
        for (const chartOptions of getOverviewChartQueryOptions(TEST_APP_ID, 'chat', periodQuery)) {
          await expect
            .poll(() => queryClient.getQueryData(chartOptions.queryKey))
            .toEqual({ data: [] })
        }
        const expectedTraceKey = consoleQuery.apps.byAppId.trace.get.queryKey({
          input: { params: { app_id: TEST_APP_ID } },
        })
        await expect
          .poll(() => queryClient.getQueryData(expectedTraceKey))
          .toMatchObject({ enabled: false, tracing_provider: null })
      } finally {
        vi.useRealTimers()
      }
    })

    it('prefetches the publish check for an unpublished evaluation tab and skips active route on keyboard focus', async () => {
      vi.setSystemTime(new Date('2026-12-02T10:00:00Z'))
      try {
        const fake = installFakeApi({
          console: {
            apps: {
              byAppId: {
                annotationSetting: {
                  get: () => ({ id: 'setting-1', enabled: false, score_threshold: 0.5 }),
                },
                annotations: {
                  count: { get: () => ({ count: 0 }) },
                  get: () => ({
                    data: [],
                    page: 1,
                    limit: APP_PAGE_LIMIT,
                    total: 0,
                    has_more: false,
                  }),
                },
              },
            },
          },
        })
        onTestFinished(fake)
        // The backend answers an unpublished app with a `null` body, which the contract does not declare.
        fake.use({
          routes: [route('GET', 'console', '/apps/:app_id/workflows/publish', () => null)],
        })

        const { screen } = await renderPrefetchSection({
          mode: 'workflow',
          url: `/app/${TEST_APP_ID}/logs`,
          workflow: null,
          evaluationEnabled: true,
          permissions: [AppACLPermission.ViewLayout, AppACLPermission.LogAndAnnotation],
        })

        // The Evaluation link stays open before publishing and checks for a published version.
        await userEvent.hover(screen.getByRole('link', { name: 'evaluation.title' }))
        await expect
          .poll(() => fake.route('GET', 'console', '/apps/:app_id/workflows/publish').mock.calls)
          .toHaveLength(1)

        // Active Logs route does not trigger a duplicate prefetch when focused.
        const logsLink = screen.getByRole('link', { name: 'common.appMenus.logs' })
        logsLink.element().focus()
        await new Promise((resolve) => setTimeout(resolve, DEFAULT_FOCUS_INTENT_DELAY_MS + 30))
        expect(fake.console.apps.byAppId.annotations.count.get).not.toHaveBeenCalled()
      } finally {
        vi.useRealTimers()
      }
    })
  })
})
