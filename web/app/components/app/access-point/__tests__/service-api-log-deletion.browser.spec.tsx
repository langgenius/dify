import type { CloudPlan } from '@dify/contracts/api/console/features/types.gen'
import type { DeploymentEdition } from '@dify/contracts/api/console/system-features/types.gen'
import { ORPCError } from '@orpc/client'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { AgentPermission } from '@/features/agent-v2/acl'
import { ServiceApiAccessCard } from '@/features/agent-v2/agent-detail/access/components/service-api-access-card'
import { consoleQuery } from '@/service/console'
import { seedAccountProfileQuery } from '@/test/console/account-profile'
import { seedCurrentWorkspaceQuery } from '@/test/console/current-workspace'
import { TEST_AGENT_ID, TEST_APP_ID } from '@/test/console/ids'
import { seedAppNetworkAccessGroup, seedNetworkAccessGroups } from '@/test/console/network-access'
import { seedFeatures, seedSystemFeatures } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { seedWorkspacePermissionsQuery } from '@/test/console/workspace-permissions'
import { setupFakeApi } from '@/test/fake-api'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createTestQueryClient } from '@/test/query-client'
import { AppACLPermission } from '@/utils/permission'
import AccessPoint from '..'
import { seedAccessPointQueries } from './access-point-query-fixtures'

let currentToggle = false
let failNextRead = false
let failNextToggle = false

const fake = setupFakeApi({
  console: {
    apps: {
      byAppId: {
        apiLogDeletionEnable: {
          get: () => {
            if (failNextRead) {
              failNextRead = false
              throw new ORPCError('INTERNAL_SERVER_ERROR', {
                status: 500,
                message: 'Temporary read failure',
              })
            }
            return { enable_api_log_deletion: currentToggle }
          },
          post: ({ body }) => {
            if (failNextToggle) {
              failNextToggle = false
              throw new ORPCError('SERVICE_UNAVAILABLE', {
                status: 503,
                message: 'Billing unavailable',
              })
            }
            currentToggle = body.enable_api_log_deletion
            return { enable_api_log_deletion: currentToggle }
          },
        },
      },
    },
    agent: {
      byAgentId: {
        apiAccess: {
          get: () => ({
            access_ready: true,
            api_key_count: 1,
            api_rph: 0,
            api_rpm: 0,
            chat_endpoint: 'https://api.example.test/v1/chat-messages',
            conversations_endpoint: 'https://api.example.test/v1/conversations',
            enabled: true,
            files_upload_endpoint: 'https://api.example.test/v1/files/upload',
            info_endpoint: 'https://api.example.test/v1/info',
            messages_endpoint: 'https://api.example.test/v1/messages',
            meta_endpoint: 'https://api.example.test/v1/meta',
            parameters_endpoint: 'https://api.example.test/v1/parameters',
            service_api_base_url: 'https://api.example.test/v1',
            stop_endpoint: 'https://api.example.test/v1/chat-messages/{task_id}/stop',
            streaming_only: true,
          }),
        },
      },
    },
  },
})

const LOG_DELETION_SWITCH_NAME = 'appOverview.overview.apiInfo.logDeletion.title'

async function renderAppAccessPoint({
  role = 'owner',
  edition = 'COMMUNITY',
  plan = 'sandbox',
  rbacEnabled = false,
  permissionKeys = [
    AppACLPermission.AccessPointView,
    AppACLPermission.AccessPointManage,
    AppACLPermission.LogAndAnnotation,
  ],
}: {
  role?: 'owner' | 'admin' | 'editor' | 'normal'
  edition?: DeploymentEdition
  plan?: CloudPlan
  rbacEnabled?: boolean
  permissionKeys?: (typeof AppACLPermission)[keyof typeof AppACLPermission][]
} = {}) {
  const queryClient = createTestQueryClient()
  seedAccountProfileQuery(queryClient)
  seedCurrentWorkspaceQuery(queryClient, { role })
  seedSystemFeatures(queryClient, {
    deployment_edition: edition,
    rbac_enabled: rbacEnabled,
  })
  seedFeatures(queryClient, {
    billing: {
      subscription: { plan },
    },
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
      mode: 'chat',
      enable_api: true,
      maintainer: 'user-2',
      permission_keys: permissionKeys,
    }),
  )
  seedAccessPointQueries(queryClient, TEST_APP_ID, [])
  // Remove seeded toggle so the real oRPC GET handler runs for authorized callers.
  queryClient.removeQueries({
    queryKey: consoleQuery.apps.byAppId.apiLogDeletionEnable.get.queryKey({
      input: { params: { app_id: TEST_APP_ID } },
    }),
  })

  const onUrlUpdate = vi.fn()
  await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <NuqsTestingAdapter onUrlUpdate={onUrlUpdate}>
        <div style={{ width: 960, height: 640 }}>
          <AccessPoint appId={TEST_APP_ID} />
        </div>
      </NuqsTestingAdapter>
    </QueryClientTestProvider>,
  )
  return { onUrlUpdate, queryClient }
}

async function renderAgentServiceApiCard({
  role = 'owner',
  permissionKeys = [AgentPermission.AccessPointManage, AgentPermission.LogManage],
}: {
  role?: 'owner' | 'admin' | 'editor'
  permissionKeys?: (typeof AgentPermission)[keyof typeof AgentPermission][]
} = {}) {
  const queryClient = createTestQueryClient()
  seedAccountProfileQuery(queryClient)
  seedCurrentWorkspaceQuery(queryClient, { role })
  seedSystemFeatures(queryClient, { deployment_edition: 'COMMUNITY', rbac_enabled: true })
  seedFeatures(queryClient)
  seedWorkspacePermissionsQuery(queryClient)
  queryClient.setQueryData(
    consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: TEST_AGENT_ID } } }),
    createAgentFixture({
      id: TEST_AGENT_ID,
      app_id: TEST_APP_ID,
      backing_app_id: TEST_APP_ID,
      hidden_app_backed: false,
      permission_keys: permissionKeys,
    }),
  )

  await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <NuqsTestingAdapter>
        <div style={{ width: 640, height: 480 }}>
          <ServiceApiAccessCard agentId={TEST_AGENT_ID} />
        </div>
      </NuqsTestingAdapter>
    </QueryClientTestProvider>,
  )
}

describe('Service API log deletion toggle', () => {
  beforeEach(() => {
    currentToggle = false
    failNextRead = false
    failNextToggle = false
  })

  it('loads persisted state, toggles ON and OFF on self-hosted, and rolls back on server failure', async () => {
    await renderAppAccessPoint({ edition: 'COMMUNITY', role: 'owner' })

    const toggle = page.getByRole('switch', { name: LOG_DELETION_SWITCH_NAME })
    await expect.element(toggle).toBeVisible()
    await expect.element(toggle).toHaveAttribute('aria-checked', 'false')

    await userEvent.click(toggle)
    await expect.element(toggle).toHaveAttribute('aria-checked', 'true')
    await vi.waitFor(() => {
      expect(fake.console.apps.byAppId.apiLogDeletionEnable.post).toHaveBeenLastCalledWith({
        params: { app_id: TEST_APP_ID },
        body: { enable_api_log_deletion: true },
      })
    })

    // Failed write reverts the switch back to the committed server state.
    failNextToggle = true
    await userEvent.click(toggle)
    await vi.waitFor(() => {
      expect(fake.console.apps.byAppId.apiLogDeletionEnable.post).toHaveBeenCalledTimes(2)
    })
    await expect.element(toggle).toHaveAttribute('aria-checked', 'true')

    // Successful disable persists cleanly.
    await userEvent.click(toggle)
    await expect.element(toggle).toHaveAttribute('aria-checked', 'false')
    await vi.waitFor(() => {
      expect(fake.console.apps.byAppId.apiLogDeletionEnable.post).toHaveBeenLastCalledWith({
        params: { app_id: TEST_APP_ID },
        body: { enable_api_log_deletion: false },
      })
    })
  })

  it('blocks enabling on Cloud sandbox with an upgrade action while still permitting disable after downgrade', async () => {
    const { onUrlUpdate } = await renderAppAccessPoint({
      edition: 'CLOUD',
      plan: 'sandbox',
      role: 'owner',
    })

    const toggle = page.getByRole('switch', { name: LOG_DELETION_SWITCH_NAME })
    await expect.element(toggle).toBeVisible()
    await expect.element(toggle).toHaveAttribute('aria-disabled', 'true')

    const upgradeButton = page.getByRole('button', { name: /upgradeBtn\.encourageShort/ })
    await expect.element(upgradeButton).toBeVisible()
    await userEvent.click(upgradeButton)
    expect(onUrlUpdate).toHaveBeenCalledWith(
      expect.objectContaining({ queryString: '?pricing=open' }),
    )
    expect(fake.console.apps.byAppId.apiLogDeletionEnable.post).not.toHaveBeenCalled()
  })

  // spec: app-log-deletion/free-and-downgraded-workspaces-cannot-use-cleanup
  it('allows the owner to disable log deletion after a Cloud workspace downgrades to sandbox', async () => {
    currentToggle = true
    await renderAppAccessPoint({
      edition: 'CLOUD',
      plan: 'sandbox',
      role: 'owner',
    })

    const toggle = page.getByRole('switch', { name: LOG_DELETION_SWITCH_NAME })
    await expect.element(toggle).toHaveAttribute('aria-checked', 'true')
    await expect.element(toggle).not.toHaveAttribute('aria-disabled', 'true')

    await userEvent.click(toggle)
    await expect.element(toggle).toHaveAttribute('aria-checked', 'false')
    await expect.element(toggle).toHaveAttribute('aria-disabled', 'true')
    await vi.waitFor(() => {
      expect(fake.console.apps.byAppId.apiLogDeletionEnable.post).toHaveBeenCalledWith({
        params: { app_id: TEST_APP_ID },
        body: { enable_api_log_deletion: false },
      })
    })
  })

  it('enables toggling freely on Cloud paid plans without showing an upgrade button', async () => {
    await renderAppAccessPoint({
      edition: 'CLOUD',
      plan: 'professional',
      role: 'owner',
    })

    const toggle = page.getByRole('switch', { name: LOG_DELETION_SWITCH_NAME })
    await expect.element(toggle).toHaveAttribute('aria-checked', 'false')
    await expect
      .element(page.getByRole('button', { name: /upgradeBtn\.encourageShort/ }))
      .not.toBeInTheDocument()

    await userEvent.click(toggle)
    await expect.element(toggle).toHaveAttribute('aria-checked', 'true')
    await vi.waitFor(() => {
      expect(fake.console.apps.byAppId.apiLogDeletionEnable.post).toHaveBeenCalledWith({
        params: { app_id: TEST_APP_ID },
        body: { enable_api_log_deletion: true },
      })
    })
  })

  // spec: app-log-deletion/an-admin-with-log-permissions-cannot-manage-the-setting
  it.each(['admin', 'editor'] as const)(
    'keeps the App Service API switch available to an %s without fetching the log deletion setting',
    async (role) => {
      await renderAppAccessPoint({ role })

      await expect
        .element(page.getByRole('switch', { name: 'appOverview.overview.apiInfo.title' }))
        .toBeEnabled()
      await expect
        .element(page.getByRole('switch', { name: LOG_DELETION_SWITCH_NAME }))
        .not.toBeInTheDocument()
      expect(fake.console.apps.byAppId.apiLogDeletionEnable.get).not.toHaveBeenCalled()
    },
  )

  // spec: app-log-deletion/an-admin-with-log-permissions-cannot-manage-the-setting
  it('keeps Agent Service API management available to an admin without fetching the log deletion setting', async () => {
    await renderAgentServiceApiCard({ role: 'admin' })

    await expect
      .element(page.getByRole('switch', { name: /agentDetail\.access\.toggleSurface/ }))
      .toBeEnabled()
    await expect
      .element(page.getByRole('switch', { name: LOG_DELETION_SWITCH_NAME }))
      .not.toBeInTheDocument()
    expect(fake.console.apps.byAppId.apiLogDeletionEnable.get).not.toHaveBeenCalled()
  })

  // spec: app-log-deletion/ee-application-permissions-restrict-the-setting
  it('hides the toggle and skips fetching for an Owner lacking App Log permission under RBAC', async () => {
    await renderAppAccessPoint({
      role: 'owner',
      edition: 'ENTERPRISE',
      rbacEnabled: true,
      permissionKeys: [AppACLPermission.AccessPointView, AppACLPermission.AccessPointManage],
    })

    await expect
      .element(page.getByRole('region', { name: 'agentV2.agentDetail.access.serviceApi.title' }))
      .toBeVisible()
    await expect
      .element(page.getByRole('switch', { name: LOG_DELETION_SWITCH_NAME }))
      .not.toBeInTheDocument()
    expect(fake.console.apps.byAppId.apiLogDeletionEnable.get).not.toHaveBeenCalled()
  })

  it('renders and persists the toggle on New Agent Service API access card using agent.app_id', async () => {
    await renderAgentServiceApiCard({
      role: 'owner',
      permissionKeys: [AgentPermission.AccessPointManage, AgentPermission.LogManage],
    })

    const toggle = page.getByRole('switch', { name: LOG_DELETION_SWITCH_NAME })
    await expect.element(toggle).toBeVisible()
    await expect.element(toggle).toHaveAttribute('aria-checked', 'false')

    await userEvent.click(toggle)
    await expect.element(toggle).toHaveAttribute('aria-checked', 'true')
    await vi.waitFor(() => {
      expect(fake.console.apps.byAppId.apiLogDeletionEnable.post).toHaveBeenCalledWith({
        params: { app_id: TEST_APP_ID },
        body: { enable_api_log_deletion: true },
      })
    })
  })

  it('shows load failure with retry instead of an off switch when reading the setting fails', async () => {
    currentToggle = true
    failNextRead = true
    await renderAppAccessPoint({ edition: 'COMMUNITY', role: 'owner' })

    await expect.element(page.getByRole('alert')).toHaveTextContent('deployments.common.loadFailed')
    await expect
      .element(page.getByRole('switch', { name: LOG_DELETION_SWITCH_NAME }))
      .not.toBeInTheDocument()

    const retryButton = page.getByRole('button', { name: 'common.operation.retry' })
    await expect.element(retryButton).toBeVisible()
    await userEvent.click(retryButton)

    const toggle = page.getByRole('switch', { name: LOG_DELETION_SWITCH_NAME })
    await expect.element(toggle).toBeVisible()
    await expect.element(toggle).toHaveAttribute('aria-checked', 'true')
    await expect.element(page.getByRole('alert')).not.toBeInTheDocument()
  })
})
