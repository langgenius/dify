import type { ConnectionsState } from '../use-connections'
import { QueryClientProvider } from '@tanstack/react-query'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { registerWebAppEventTracker } from '@/app/components/base/amplitude/web-app-event'
import { webAppQuery } from '@/service/webapp'
import { TEST_APP_ID } from '@/test/console/ids'
import { createTestNavigation } from '@/test/next-navigation'
import { createTestQueryClient } from '@/test/query-client'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { testApiKeySchema } from '@/test/webapp-credential-schema'
import { getWebAppEntryState, WebAppEntryContext } from '../../webapp-entry'
import { ConnectionsContext } from '../use-connections'
import WebAppConnectionSetup from '../webapp-connection-setup'

const revision = '00000000-0000-4000-8000-000000000011'
const connectionId = '00000000-0000-4000-8000-000000000021'

it.each(['workflow', 'advanced-chat'] as const)(
  'tracks the authenticated %s preflight after the tracker is ready',
  async (appMode) => {
    onTestFinished(guardUnexpectedFetch())
    const track = vi.fn()
    const onStart = vi.fn()
    const onConnect = vi.fn(async () => {})
    const hasSavedConnection = appMode === 'advanced-chat'
    const { NavigationProvider } = createTestNavigation({
      url: hasSavedConnection ? '/chat/preflight-test' : '/workflow/preflight-test',
    })
    const client = createTestQueryClient()
    const entry = getWebAppEntryState({
      app: { app_id: TEST_APP_ID, mode: appMode },
      parameters: {
        account_login_enabled: true,
        console_web_url: '',
        allow_anonymous_end_user_auth: false,
        requires_end_user_connections: true,
        connection_revision: revision,
        connection_requirements: [],
      },
      loginStatus: { logged_in: true, app_logged_in: true },
      canAccess: true,
      appDataReady: true,
      hasError: false,
    })
    const current: ConnectionsState = {
      getApiKeySchemaOptions: (nodeId) => ({
        ...webAppQuery.connections.credentialSchema.get.queryOptions({
          input: { query: { connection_revision: revision, node_id: nodeId } },
        }),
        queryFn: async () => testApiKeySchema,
      }),
      services: [
        {
          id: 'tool-node',
          name: 'GitHub',
          description: 'Search repositories',
          methods: ['oauth', 'api-key'],
          availableConnections: hasSavedConnection
            ? [{ id: connectionId, name: 'GitHub account', method: 'oauth', status: 'active' }]
            : [],
        },
      ],
      selections: {},
      sourceNodeByNodeId: { 'tool-node': 'tool-node' },
      status: 'ready',
      error: null,
      onConnectionChange: vi.fn(),
      onConnect,
      onReplace: vi.fn(),
      onRemove: vi.fn(),
      onReconnect: vi.fn(),
      isMutating: false,
      hasMoreConnections: false,
      isFetchingMoreConnections: false,
      loadMoreConnections: vi.fn(),
      retry: vi.fn(),
      canRun: false,
      runConfiguration: null,
      preflight: {
        status: 'ready',
        response: { ready: false, connection_revision: revision, connections: [] },
        error: null,
        canRetry: false,
        retry: vi.fn(),
      },
    }
    const setup = (state: ConnectionsState) => (
      <QueryClientProvider client={client}>
        <NavigationProvider>
          <WebAppEntryContext value={entry}>
            <ConnectionsContext value={state}>
              <WebAppConnectionSetup onStart={onStart} />
            </ConnectionsContext>
          </WebAppEntryContext>
        </NavigationProvider>
      </QueryClientProvider>
    )
    const screen = await render(setup(current))
    const title = screen.getByRole('heading', { name: 'share.connections.setup.title' })
    const start = screen.getByRole('button', { name: 'share.connections.setup.startUsingApp' })
    await expect.element(title).toBeVisible()
    await expect.element(start).toBeDisabled()
    expect(track).not.toHaveBeenCalled()

    onTestFinished(registerWebAppEventTracker(track))
    await expect
      .poll(() => track.mock.calls)
      .toEqual([
        ['end_user_auth_preflight', { action: 'shown', app_id: TEST_APP_ID, app_mode: appMode }],
      ])

    const selector = screen.getByRole('button', { name: 'GitHub' })
    if (hasSavedConnection) await selector.click()
    await page
      .getByRole('button', {
        name: hasSavedConnection
          ? 'share.connections.accounts.addAccount'
          : 'share.connections.setup.connect',
      })
      .click()
    expect(onConnect).toHaveBeenCalledExactlyOnceWith('tool-node', 'oauth')
    const addKeyLabel = 'share.connections.setup.addApiKey'
    if (hasSavedConnection) await selector.click()
    await page.getByRole('button', { name: addKeyLabel }).click()
    const keyDialog = page.getByRole('dialog', { name: addKeyLabel })
    await expect.element(keyDialog).toBeVisible()
    await keyDialog.getByRole('button', { name: 'common.operation.cancel' }).click()
    await expect.element(keyDialog).not.toBeInTheDocument()
    expect(onConnect).toHaveBeenCalledOnce()

    const runConfiguration = {
      connection_revision: revision,
      connections: { 'tool-node': connectionId },
    }
    await screen.rerender(
      setup({
        ...current,
        canRun: true,
        runConfiguration,
        preflight: {
          ...current.preflight,
          response: {
            ready: true,
            connection_revision: revision,
            connections: [
              {
                node_id: 'tool-node',
                connection_id: connectionId,
                status: 'connected',
                check: null,
              },
            ],
          },
        },
      }),
    )
    await start.click()
    expect(onStart).toHaveBeenCalledOnce()
    expect(track.mock.calls).toEqual(
      ['shown', 'connect_clicked', 'connect_clicked', 'start_app_clicked'].map((action) => [
        'end_user_auth_preflight',
        { action, app_id: TEST_APP_ID, app_mode: appMode },
      ]),
    )
  },
)
