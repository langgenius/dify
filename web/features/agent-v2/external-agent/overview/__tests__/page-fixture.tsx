import { createInstance } from 'i18next'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import app from '@/i18n/locales/en-US/app.json'
import common from '@/i18n/locales/en-US/common.json'
import {
  createExternalAgentCapabilities,
  createExternalAgentDetail,
  createExternalAgentReferences,
} from '@/test/console/external-agents'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import {
  createExternalOperation,
  createExternalVerification,
} from '../../../roster/__tests__/external-connection-fixture'
import { ExternalAgentOverviewPage } from '../page'

export function createOverviewPageFixture() {
  const server = { detail: createExternalAgentDetail() }
  const api = setupFakeApi({
    console: {
      externalAgents: {
        capabilities: { get: () => createExternalAgentCapabilities() },
        verify: { post: () => createExternalVerification() },
        byAgentId: {
          get: () => server.detail,
          connection: { put: () => createExternalOperation({ kind: 'update_connection' }) },
          references: {
            get: () =>
              createExternalAgentReferences({
                apps: [
                  {
                    app_id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
                    name: 'Approvals',
                    status: 'normal',
                    mode: 'workflow',
                    node_ids: ['external'],
                    icon_type: null,
                    icon: null,
                    icon_background: null,
                    icon_url: null,
                  },
                ],
              }),
          },
          tracing: {
            put: ({ body }) => {
              server.detail = {
                ...server.detail,
                asset: { ...server.detail.asset, tracing_enabled: body.enabled },
              }
              return server.detail.asset
            },
          },
          delete: () => undefined,
        },
      },
      workspaces: { current: { members: { get: () => ({ accounts: [] }) } } },
      externalAgentTests: { leavePage: { post: () => ({ result: 'success' }) } },
    },
  })

  function requests() {
    const agents = api.console.externalAgents
    const agent = agents.byAgentId
    return {
      detail: agent.get,
      references: agent.references.get,
      capabilities: agents.capabilities.get,
      tracing: agent.tracing.put,
      verify: agents.verify.post,
      saveConnection: agent.connection.put,
      remove: agent.delete,
      leavePage: api.console.externalAgentTests.leavePage.post,
    }
  }

  beforeEach(() => {
    server.detail = createExternalAgentDetail()
    server.detail.asset.name = 'Live Reviewer'
  })

  async function setup(role: 'owner' | 'normal' = 'owner') {
    await page.viewport(1512, 982)
    const i18n = createInstance()
    await i18n.init({
      lng: 'en-US',
      keySeparator: false,
      resources: { 'en-US': { agentRoster, app, common } },
      interpolation: { escapeValue: false },
    })
    const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper({
      currentWorkspace: { role, id: server.detail.asset.tenant_id },
    })
    const { NavigationProvider, router } = createTestNavigation({
      url: `/external-agent/${server.detail.asset.id}/overview`,
    })
    const view = await render(
      <QueryProvider>
        <NavigationProvider>
          <NuqsTestingAdapter hasMemory>
            <I18nextProvider i18n={i18n}>
              <div className="flex h-screen min-w-0 flex-col">
                <ExternalAgentOverviewPage agentId={server.detail.asset.id} />
              </div>
              <AppToaster timeout={0} />
            </I18nextProvider>
          </NuqsTestingAdapter>
        </NavigationProvider>
      </QueryProvider>,
    )
    const { leavePage } = requests()
    onTestFinished(async () => {
      toast.dismiss()
      await view.unmount()
      queryClient.clear()
    })
    return {
      router,
      async unmountSession() {
        await view.unmount()
        await vi.waitFor(() => expect(leavePage).toHaveBeenCalledOnce())
      },
    }
  }

  return { requests, server, setup }
}
