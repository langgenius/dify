import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import { act, fireEvent, screen } from '@testing-library/react'
import { getInitialCompletionLogListQueryOptions } from '@/app/components/app/log/list-query'
import { getInitialWorkflowLogListQueryOptions } from '@/app/components/app/workflow-log/list-query'
import { APP_PAGE_LIMIT } from '@/config'
import { DEFAULT_FOCUS_INTENT_DELAY_MS } from '@/hooks/use-prefetch-on-intent'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { appWorkflowQueryOptions } from '@/service/workflow-queries'
import { seedAccountProfileQuery } from '@/test/console/account-profile'
import {
  renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter,
  seedFeatures,
  seedSystemFeatures,
} from '@/test/console/query-data'
import { seedWorkspacePermissionsQuery } from '@/test/console/workspace-permissions'
import { createAccessPolicyFixture } from '@/test/fixtures/access-policy'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { createTestQueryClient } from '@/test/query-client'
import { AppACLPermission } from '@/utils/permission'
import AppDetailSection from '../app-detail-section'

const testNavigation = createTestNavigation({ url: '/app/app-1/overview' })
const renderWithConsoleQuery = createRouterTestRenderer(
  renderWithConsoleQueryWithoutRouter,
  testNavigation,
)

const api = vi.hoisted(() => ({
  workflowLogs: vi.fn(),
  completionLogs: vi.fn(),
  annotationsCount: vi.fn(),
  publishWorkflow: vi.fn(),
  listEnvironments: vi.fn(),
  listDeployments: vi.fn(),
  accessPolicy: vi.fn(),
  whitelist: vi.fn(),
  whitelistConfig: vi.fn(),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.byAppId.workflowAppLogs.get': (input) => api.workflowLogs(input),
      'apps.byAppId.completionConversations.get': (input) => api.completionLogs(input),
      'apps.byAppId.annotations.count.get': (input) => api.annotationsCount(input),
      'apps.byAppId.workflows.publish.get': (input) => api.publishWorkflow(input),
      'apps.byAppId.server.get': () => ({
        id: 'server-1',
        server_code: 'code-1',
        name: 'MCP',
        description: '',
        parameters: {},
        status: 'inactive' as const,
      }),
      'enterprise.appDeploy.deploymentService.listAppEnvironments': (input) =>
        api.listEnvironments(input),
      'enterprise.appDeploy.deploymentService.listEnvironmentDeployments': (input) =>
        api.listDeployments(input),
      'workspaces.current.rbac.apps.byAppId.accessPolicy.get': (input) => api.accessPolicy(input),
      'workspaces.current.rbac.apps.byAppId.whitelist.get': (input) => api.whitelist(input),
      'workspaces.current.rbac.apps.byAppId.whitelistConfig.get': (input) =>
        api.whitelistConfig(input),
    }),
  }
})

function renderAppDetailSection({
  mode = 'workflow',
  pathname = '/app/app-1/overview',
  enableAppDeploy = true,
  workflow = { id: 'wf-1', type: 'workflow' },
}: {
  mode?: AppDetailWithSite['mode']
  pathname?: string
  enableAppDeploy?: boolean
  workflow?: AppDetailWithSite['workflow']
} = {}) {
  testNavigation.navigate(pathname)
  const queryClient = createTestQueryClient()
  seedAccountProfileQuery(queryClient, { id: 'user-1', timezone: 'Asia/Shanghai' })
  seedSystemFeatures(queryClient, {
    deployment_edition: 'ENTERPRISE',
    rbac_enabled: true,
    enable_app_deploy: enableAppDeploy,
  })
  seedFeatures(queryClient, {
    evaluation_enabled: true,
    evaluation_upgrade_available: false,
  })
  seedWorkspacePermissionsQuery(queryClient)
  queryClient.setQueryData(
    consoleQuery.apps.byAppId.get.queryKey({ input: { params: { app_id: 'app-1' } } }),
    createAppDetailFixture({
      id: 'app-1',
      name: 'Sidebar App',
      mode,
      workflow,
      permission_keys: [
        AppACLPermission.ViewLayout,
        AppACLPermission.Edit,
        AppACLPermission.AccessPointView,
        AppACLPermission.Deploy,
        AppACLPermission.LogAndAnnotation,
        AppACLPermission.Monitor,
        AppACLPermission.AccessConfig,
      ],
    }),
  )
  return renderWithConsoleQuery(<AppDetailSection />, { queryClient })
}

beforeEach(() => {
  for (const mock of Object.values(api)) mock.mockReset()
  api.workflowLogs.mockResolvedValue({
    data: [],
    page: 1,
    limit: APP_PAGE_LIMIT,
    total: 0,
    has_more: false,
  })
  api.completionLogs.mockResolvedValue({
    data: [],
    page: 1,
    limit: APP_PAGE_LIMIT,
    total: 0,
    has_more: false,
  })
  api.annotationsCount.mockResolvedValue({ count: 0 })
  api.publishWorkflow.mockResolvedValue({
    id: 'wf-1',
    graph: { nodes: [], edges: [] },
  })
  api.listEnvironments.mockResolvedValue({ items: [] })
  api.listDeployments.mockResolvedValue({ items: [] })
  api.accessPolicy.mockResolvedValue(createAccessPolicyFixture())
  api.whitelist.mockResolvedValue({ items: [] })
  api.whitelistConfig.mockResolvedValue({ whitelist: [] })
})

describe('AppDetailSection intent prefetching (workflow, deploy, access-config, completion)', () => {
  it.each([true, false])(
    'prefetches Access Point environments only with deployment support (enabled: %s)',
    async (enableAppDeploy) => {
      vi.useFakeTimers()
      try {
        renderAppDetailSection({ mode: 'advanced-chat', enableAppDeploy })
        fireEvent.focus(screen.getByRole('link', { name: 'common.appMenus.accessPoint' }))
        await act(async () => {
          await vi.advanceTimersByTimeAsync(DEFAULT_FOCUS_INTENT_DELAY_MS)
        })
        expect(api.publishWorkflow).toHaveBeenCalledTimes(1)
        expect(api.listEnvironments).toHaveBeenCalledTimes(enableAppDeploy ? 1 : 0)
        expect(api.listDeployments).not.toHaveBeenCalled()
      } finally {
        vi.useRealTimers()
      }
    },
  )

  it('prefetches workflow logs on sustained hover, skips fast sweeps, and populates the exact query key', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.setSystemTime(new Date('2026-12-02T10:00:00Z'))
    try {
      const { queryClient } = renderAppDetailSection({
        mode: 'workflow',
        pathname: '/app/app-1/overview',
      })
      const logsLink = screen.getByRole('link', { name: 'common.appMenus.logs' })
      const expectedKey = getInitialWorkflowLogListQueryOptions({
        appId: 'app-1',
        timezone: 'Asia/Shanghai',
        planState: 'unrestricted',
      }).queryKey

      // Fast hover sweep fires 0 requests.
      fireEvent.pointerEnter(logsLink)
      await act(async () => {
        await vi.advanceTimersByTimeAsync(100)
      })
      fireEvent.pointerLeave(logsLink)
      await act(async () => {
        await vi.advanceTimersByTimeAsync(200)
      })
      expect(api.workflowLogs).not.toHaveBeenCalled()

      // Sustained hover fires 1 request and populates exact workflow log query key.
      fireEvent.pointerEnter(logsLink)
      await act(async () => {
        await vi.advanceTimersByTimeAsync(150)
      })
      expect(api.workflowLogs).toHaveBeenCalledTimes(1)
      expect(queryClient.getQueryData(expectedKey)).toMatchObject({ data: [] })

      // Repeat hover within staleTime fires 0 extra requests.
      fireEvent.pointerLeave(logsLink)
      fireEvent.pointerEnter(logsLink)
      await act(async () => {
        await vi.advanceTimersByTimeAsync(150)
      })
      expect(api.workflowLogs).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
  })

  it('prefetches prompt-eng, deploy, and access-config tabs using exact destination query keys', async () => {
    vi.useFakeTimers()
    try {
      const { queryClient } = renderAppDetailSection({
        mode: 'workflow',
        pathname: '/app/app-1/overview',
      })

      const promptEngLink = screen.getByRole('link', { name: 'common.appMenus.promptEng' })
      const deployLink = screen.getByRole('link', { name: 'common.appMenus.deploy' })
      const accessConfigLink = screen.getByRole('link', {
        name: 'navigation.settings.resourceAccess',
      })

      fireEvent.focus(promptEngLink)
      await act(async () => {
        await vi.advanceTimersByTimeAsync(DEFAULT_FOCUS_INTENT_DELAY_MS)
      })
      expect(api.publishWorkflow).toHaveBeenCalledTimes(1)
      expect(queryClient.getQueryData(appWorkflowQueryOptions('app-1').queryKey)).toMatchObject({
        id: 'wf-1',
      })

      fireEvent.focus(deployLink)
      await act(async () => {
        await vi.advanceTimersByTimeAsync(DEFAULT_FOCUS_INTENT_DELAY_MS)
      })
      expect(api.listEnvironments).toHaveBeenCalledTimes(1)
      expect(api.listDeployments).toHaveBeenCalledTimes(1)
      expect(
        queryClient.getQueryData(
          consoleQuery.enterprise.appDeploy.deploymentService.listAppEnvironments.queryKey({
            input: { params: { app_id: 'app-1' } },
          }),
        ),
      ).toEqual({ items: [] })
      expect(
        queryClient.getQueryData(
          consoleQuery.enterprise.appDeploy.deploymentService.listEnvironmentDeployments.queryKey({
            input: { params: { app_id: 'app-1' } },
          }),
        ),
      ).toEqual({ items: [] })

      fireEvent.pointerEnter(accessConfigLink)
      await act(async () => {
        await vi.advanceTimersByTimeAsync(150)
      })
      const language = getAccessControlTemplateLanguage('en-US')
      expect(api.accessPolicy).toHaveBeenCalledTimes(1)
      expect(api.whitelist).toHaveBeenCalledTimes(1)
      expect(api.whitelistConfig).toHaveBeenCalledTimes(1)
      expect(
        queryClient.getQueryData(
          consoleQuery.workspaces.current.rbac.apps.byAppId.accessPolicy.get.queryKey({
            input: { params: { app_id: 'app-1' }, query: { language } },
          }),
        ),
      ).toBeDefined()
    } finally {
      vi.useRealTimers()
    }
  })

  it('prefetches completion logs and annotations count on focus for completion apps', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.setSystemTime(new Date('2026-12-02T10:00:00Z'))
    try {
      const { queryClient } = renderAppDetailSection({
        mode: 'completion',
        pathname: '/app/app-1/overview',
        workflow: null,
      })
      const logsLink = screen.getByRole('link', { name: 'common.appMenus.logs' })
      const expectedKey = getInitialCompletionLogListQueryOptions({
        appId: 'app-1',
        planState: 'unrestricted',
        timezone: 'Asia/Shanghai',
      }).queryKey

      fireEvent.focus(logsLink)
      await act(async () => {
        await vi.advanceTimersByTimeAsync(DEFAULT_FOCUS_INTENT_DELAY_MS)
      })
      expect(api.completionLogs).toHaveBeenCalledTimes(1)
      expect(api.annotationsCount).toHaveBeenCalledTimes(1)
      expect(queryClient.getQueryData(expectedKey)).toMatchObject({ data: [] })
    } finally {
      vi.useRealTimers()
    }
  })
})
