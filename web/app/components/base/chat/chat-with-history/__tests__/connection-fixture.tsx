import type { PropsWithChildren } from 'react'
import type { ChatWithHistoryContextValue } from '../context'
import type { ConnectionsState } from '@/app/components/share/connections/use-connections'
import type { WebAppEntryState } from '@/app/components/share/webapp-entry'
import { ConnectionsContext } from '@/app/components/share/connections/use-connections'
import { getWebAppEntryState, WebAppEntryContext } from '@/app/components/share/webapp-entry'
import { webAppQuery } from '@/service/webapp'
import { createChatConfigFixture } from '@/test/fixtures/chat'
import { testApiKeySchema } from '@/test/webapp-credential-schema'

export const checkedRevision = '55555555-5555-4555-8555-555555555555'
export const selectedConnectionId = '11111111-1111-4111-8111-111111111111'

export function createChatAccountEntry(accountLoginEnabled: boolean): WebAppEntryState {
  return getWebAppEntryState({
    parameters: {
      account_login_enabled: accountLoginEnabled,
      allow_anonymous_end_user_auth: false,
      connection_requirements: [],
      connection_revision: null,
      console_web_url: '',
      requires_end_user_connections: false,
    },
    loginStatus: { logged_in: false, app_logged_in: true },
    canAccess: true,
    appDataReady: true,
    hasError: false,
  })
}

export const chatConnectionEntry: WebAppEntryState = {
  status: 'connections-pending',
  account: 'authenticated',
  parameters: {
    account_login_enabled: true,
    console_web_url: 'https://accounts.example.com',
    allow_anonymous_end_user_auth: false,
    requires_end_user_connections: true,
    connection_revision: '44444444-4444-4444-8444-444444444444',
    connection_requirements: [
      {
        node_id: 'github-node',
        node_ids: ['github-node'],
        provider: 'langgenius/github/github',
        provider_label: 'GitHub',
        verified: false,
        allowed_credential_types: ['oauth2'],
        plugin_unique_identifier: 'langgenius/github:1.0.0@digest',
        title: 'Find repositories',
        purpose: 'Find sources for research.',
        icon: '/github.svg',
        icon_dark: null,
      },
    ],
  },
  canRun: false,
  showSignIn: false,
}

export function createChatConnections(overrides: Partial<ConnectionsState> = {}): ConnectionsState {
  return {
    getApiKeySchemaOptions: (nodeId) => ({
      ...webAppQuery.connections.credentialSchema.get.queryOptions({
        input: { query: { connection_revision: checkedRevision, node_id: nodeId } },
      }),
      queryFn: async () => testApiKeySchema,
    }),
    services: [
      {
        id: 'github-node',
        name: 'Find repositories',
        description: 'Find sources for research.',
        methods: ['oauth'],
        selectedConnectionId,
        availableConnections: [
          {
            id: selectedConnectionId,
            name: 'research@example.com',
            method: 'oauth',
            status: 'active',
          },
        ],
      },
    ],
    selections: { 'github-node': selectedConnectionId },
    sourceNodeByNodeId: { 'github-node': 'github-node' },
    status: 'ready',
    error: null,
    onConnectionChange: vi.fn(),
    onConnect: vi.fn().mockResolvedValue(undefined),
    onReplace: vi.fn().mockResolvedValue(undefined),
    onRemove: vi.fn().mockResolvedValue(undefined),
    onReconnect: vi.fn().mockResolvedValue(undefined),
    isMutating: false,
    hasMoreConnections: false,
    isFetchingMoreConnections: false,
    loadMoreConnections: vi.fn(),
    retry: vi.fn(),
    canRun: true,
    runConfiguration: {
      connection_revision: checkedRevision,
      connections: { 'github-node': selectedConnectionId },
    },
    preflight: {
      status: 'ready',
      response: {
        connection_revision: checkedRevision,
        ready: true,
        connections: [
          {
            node_id: 'github-node',
            connection_id: selectedConnectionId,
            status: 'connected',
            check: null,
          },
        ],
      },
      error: null,
      canRetry: false,
      retry: vi.fn(),
    },
    ...overrides,
  }
}

export function withChatConnections({
  state,
  children,
  entry,
}: PropsWithChildren<{ state?: ConnectionsState; entry?: WebAppEntryState }>) {
  if (!state && !entry) return <>{children}</>
  return (
    <WebAppEntryContext value={entry ?? chatConnectionEntry}>
      <ConnectionsContext value={state ?? null}>{children}</ConnectionsContext>
    </WebAppEntryContext>
  )
}

const savedConversationId = '00000000-0000-4000-8000-000000000031'

export const createHistoryContext = (): ChatWithHistoryContextValue => ({
  appData: {
    app_id: 'test-app',
    mode: 'advanced-chat',
    custom_config: null,
    site: { title: 'Repository assistant' },
  },
  appMeta: { tool_icons: {} },
  appParams: createChatConfigFixture(),
  currentConversationId: savedConversationId,
  currentConversationItem: {
    id: savedConversationId,
    name: 'Repository research',
    inputs: {},
    introduction: '',
  },
  appPrevChatTree: [],
  newConversationInputs: {},
  newConversationInputsRef: { current: {} },
  inputsForms: [],
  isInstalledApp: false,
  currentChatInstanceRef: { current: { handleStop: vi.fn() } },
  setIsResponding: vi.fn(),
  setClearChatList: vi.fn(),
  conversationList: [],
  sidebarCollapseState: false,
  handleSidebarCollapse: vi.fn(),
  handlePinConversation: vi.fn(),
  handleUnpinConversation: vi.fn(),
  handleDeleteConversation: vi.fn(),
  conversationRenaming: false,
  handleRenameConversation: vi.fn(),
  handleNewConversation: vi.fn(),
  handleNewConversationInputsChange: vi.fn(),
  handleStartChat: (callback) => callback?.(),
  handleChangeConversation: vi.fn(),
  handleNewConversationCompleted: vi.fn(),
  handleFeedback: vi.fn().mockResolvedValue(undefined),
  pinnedConversationList: [],
  chatShouldReloadKey: '',
  isBelowSm: false,
  currentConversationInputs: {},
  setCurrentConversationInputs: vi.fn(),
  allInputsHidden: false,
  appId: 'test-app',
})
