import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { consoleQuery } from '@/service/console'
import { seedAccountProfileQuery } from '@/test/console/account-profile'
import { TEST_APP_ID } from '@/test/console/ids'
import { seedFeatures, seedSystemFeatures } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { seedWorkspacePermissionsQuery } from '@/test/console/workspace-permissions'
import { setupFakeApi } from '@/test/fake-api'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createWorkflowResponseFixture } from '@/test/fixtures/workflow-response'
import { createTestNavigation } from '@/test/navigation'
import { createTestQueryClient } from '@/test/query-client'
import { AppACLPermission } from '@/utils/permission'
import AppDetailSection from '../app-detail-section'

const fake = setupFakeApi({
  console: {
    apps: {
      byAppId: {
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
        triggers: { get: () => ({ data: [] }) },
        workflows: { publish: { get: () => createWorkflowResponseFixture() } },
      },
    },
    enterprise: {
      appDeploy: { deploymentService: { listAppEnvironments: () => ({ data: [] }) } },
    },
  },
})

it.each([
  ['CLOUD', false],
  ['COMMUNITY', false],
  ['ENTERPRISE', false],
  ['ENTERPRISE', true],
] as const)(
  'prefetches Access Point queries on hover in %s with deployment enabled: %s',
  async (deploymentEdition, enableAppDeploy) => {
    const queryClient = createTestQueryClient()
    const input = { params: { app_id: TEST_APP_ID } }
    seedAccountProfileQuery(queryClient)
    seedSystemFeatures(queryClient, {
      deployment_edition: deploymentEdition,
      rbac_enabled: true,
      enable_app_deploy: enableAppDeploy,
    })
    seedFeatures(queryClient)
    seedWorkspacePermissionsQuery(queryClient)
    queryClient.setQueryData(
      consoleQuery.apps.byAppId.get.queryKey({ input }),
      createAppDetailFixture({
        id: TEST_APP_ID,
        mode: 'workflow',
        permission_keys: [
          AppACLPermission.AccessPointView,
          AppACLPermission.ViewLayout,
          ...(!enableAppDeploy ? [AppACLPermission.Deploy] : []),
        ],
      }),
    )
    const { NavigationProvider } = createTestNavigation({
      url: `/app/${TEST_APP_ID}/workflow`,
    })
    const screen = await render(
      <NavigationProvider>
        <QueryClientTestProvider queryClient={queryClient}>
          <AppDetailSection />
        </QueryClientTestProvider>
      </NavigationProvider>,
    )

    await userEvent.hover(screen.getByRole('link', { name: 'common.appMenus.accessPoint' }))
    await expect
      .element(screen.getByRole('link', { name: 'common.appMenus.deploy' }))
      .not.toBeInTheDocument()

    const app = fake.console.apps.byAppId
    await expect.poll(() => app.server.get.mock.calls).toEqual([[input]])
    await expect.poll(() => app.workflows.publish.get.mock.calls).toEqual([[input]])
    await expect.poll(() => app.triggers.get.mock.calls).toEqual([[input]])

    const environments = consoleQuery.enterprise.appDeploy.deploymentService.listAppEnvironments
    const environmentKey = environments.queryKey({ input })
    await expect
      .poll(() => queryClient.getQueryState(environmentKey)?.status)
      .toBe(enableAppDeploy ? 'success' : undefined)
    expect(
      fake.console.enterprise.appDeploy.deploymentService.listAppEnvironments.mock.calls,
    ).toEqual(enableAppDeploy ? [[input]] : [])
  },
)
