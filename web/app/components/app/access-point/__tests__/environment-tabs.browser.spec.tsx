import type { DeploymentEdition } from '@dify/contracts/api/console/system-features/types.gen'
import type { AppEnvironment } from '@dify/contracts/enterprise-app-deploy/types.gen'
import { EnvironmentStatus } from '@dify/contracts/enterprise-app-deploy/types.gen'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { page, userEvent } from 'vite-plus/test/browser'
import { consoleQuery } from '@/service/console'
import { seedAccountProfileQuery } from '@/test/console/account-profile'
import { seedCurrentWorkspaceQuery } from '@/test/console/current-workspace'
import { TEST_APP_ID } from '@/test/console/ids'
import { seedAppNetworkAccessGroup, seedNetworkAccessGroups } from '@/test/console/network-access'
import { seedSystemFeatures } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { seedWorkspacePermissionsQuery } from '@/test/console/workspace-permissions'
import { setupFakeApi } from '@/test/fake-api'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createTestQueryClient } from '@/test/query-client'
import { render } from '@/test/render-with-router'
import { AppACLPermission } from '@/utils/permission'
import AccessPoint from '..'
import { seedAccessPointQueries } from './access-point-query-fixtures'

const builtInName = 'workflow.nodes.common.memories.builtIn'
const fake = setupFakeApi({
  console: {
    enterprise: {
      appDeploy: {
        deploymentService: {
          listAppEnvironments: () => ({ data: [] }),
        },
      },
    },
  },
})

async function renderAccessPoint(
  names = ['test-1'],
  edition: DeploymentEdition = 'ENTERPRISE',
  enableAppDeploy = true,
) {
  const queryClient = createTestQueryClient()
  seedAccountProfileQuery(queryClient)
  seedCurrentWorkspaceQuery(queryClient)
  seedSystemFeatures(queryClient, {
    deployment_edition: edition,
    enable_app_deploy: enableAppDeploy,
  })
  if (edition === 'CLOUD') {
    seedNetworkAccessGroups(queryClient)
    seedAppNetworkAccessGroup(queryClient, TEST_APP_ID)
  }
  seedWorkspacePermissionsQuery(queryClient)
  queryClient.setQueryData(
    consoleQuery.apps.byAppId.get.queryKey({ input: { params: { app_id: TEST_APP_ID } } }),
    createAppDetailFixture({
      id: TEST_APP_ID,
      mode: 'workflow',
      maintainer: 'user-2',
      permission_keys: [AppACLPermission.AccessPointView],
    }),
  )
  const environments: AppEnvironment[] = names.map((name, index) => ({
    id: `environment-${index}`,
    display_name: name,
    description: '',
    status: EnvironmentStatus.ENVIRONMENT_STATUS_READY,
    in_use: true,
  }))
  if (environments.length > 0) {
    queryClient.setQueryData(
      consoleQuery.enterprise.appDeploy.deploymentService.listAppEnvironments.queryKey({
        input: { params: { app_id: TEST_APP_ID } },
      }),
      { data: environments },
    )
  }
  seedAccessPointQueries(
    queryClient,
    TEST_APP_ID,
    environments.map(({ id }) => id),
  )
  const onUrlUpdate = vi.fn()
  const screen = await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <NuqsTestingAdapter onUrlUpdate={onUrlUpdate}>
        <div style={{ width: 320, height: 480 }}>
          <AccessPoint appId={TEST_APP_ID} />
        </div>
      </NuqsTestingAdapter>
    </QueryClientTestProvider>,
  )
  return { screen, onUrlUpdate }
}

it('moves focus and activates the focused environment only with Enter', async () => {
  const { screen, onUrlUpdate } = await renderAccessPoint()
  const builtIn = screen.getByRole('tab', { name: builtInName })
  const deployed = screen.getByRole('tab', { name: 'test-1' })
  await userEvent.tab()
  await expect.element(builtIn).toHaveFocus()

  await userEvent.keyboard('{ArrowRight}')
  await expect.element(deployed).toHaveFocus()
  await expect.element(builtIn).toHaveAttribute('aria-selected', 'true')
  await expect.element(deployed).toHaveAttribute('aria-selected', 'false')
  expect(onUrlUpdate).not.toHaveBeenCalled()

  await userEvent.keyboard('{ArrowLeft}')
  await expect.element(builtIn).toHaveFocus()
  await userEvent.keyboard('{ArrowRight}')
  await expect.element(deployed).toHaveFocus()
  expect(onUrlUpdate).not.toHaveBeenCalled()

  await userEvent.keyboard('{Enter}')
  await expect.element(deployed).toHaveAttribute('aria-selected', 'true')
  await expect
    .element(
      screen.getByRole('heading', { name: 'agentV2.agentDetail.access.webApp.title', level: 2 }),
    )
    .toBeVisible()
  await expect
    .element(
      screen.getByText('deployments.studio.accessPoint.unsupportedInDeployedEnvironment').nth(0),
    )
    .toBeVisible()
  expect(onUrlUpdate).toHaveBeenCalledWith(
    expect.objectContaining({ queryString: '?environment=environment-0' }),
  )
})

it('focuses the first and last tabs with Home and End without activating them', async () => {
  await page.viewport(320, 640)
  const { screen, onUrlUpdate } = await renderAccessPoint([
    'Staging',
    'Canary',
    'Production with long name',
  ])
  await userEvent.tab()
  await userEvent.keyboard('{End}')
  const lastTab = screen.getByRole('tab', { name: 'Production with long name' })
  await expect.element(lastTab).toHaveFocus()
  await expect.element(lastTab).toHaveAttribute('aria-selected', 'false')
  expect(onUrlUpdate).not.toHaveBeenCalled()

  await userEvent.keyboard('{Home}')
  const firstTab = screen.getByRole('tab', { name: builtInName })
  await expect.element(firstTab).toHaveFocus()
  expect(onUrlUpdate).not.toHaveBeenCalled()
})

it.each(['CLOUD', 'COMMUNITY', 'ENTERPRISE'] as const)(
  'shows built-in access points without requesting deployment environments on %s',
  async (edition) => {
    const { screen } = await renderAccessPoint([], edition, false)

    await expect
      .element(screen.getByRole('region', { name: 'common.appMenus.accessPoint' }))
      .toBeVisible()
    expect(
      fake.console.enterprise.appDeploy.deploymentService.listAppEnvironments,
    ).not.toHaveBeenCalled()
  },
)
