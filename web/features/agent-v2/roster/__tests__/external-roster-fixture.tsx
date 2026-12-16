import type {
  ExternalAgentAssetResponse,
  ExternalAgentListResponse,
} from '@dify/contracts/api/console/external-agents/types.gen'
import type { DeploymentEdition } from '@dify/contracts/api/console/system-features/types.gen'
import type { GetWorkspacesCurrentSummaryResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { Mock } from 'vite-plus/test'
import type { Locale } from '@/i18n/locale'
import type { ConsoleClient } from '@/service/console'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { ORPCError } from '@orpc/client'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { beforeEach, onTestFinished } from 'vite-plus/test'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import app from '@/i18n/locales/en-US/app.json'
import common from '@/i18n/locales/en-US/common.json'
import navigation from '@/i18n/locales/en-US/navigation.json'
import {
  createExternalAgentAsset,
  createExternalAgentCapabilities,
  createExternalAgentDetail,
  createExternalAgentReferences,
} from '@/test/console/external-agents'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { ExternalRoster } from '../external-roster'
import RosterPage from '../page'

type RosterRequests = Record<
  'list' | 'capabilities' | 'detail' | 'references' | 'info' | 'enabled' | 'remove' | 'difyList',
  Mock
>

export const vendorId = '44444444-4444-4444-8444-444444444444'
export const server: { assets: ExternalAgentAssetResponse[] } = { assets: [] }

export async function createRosterFixture({
  deploymentEdition = 'COMMUNITY',
  locale = 'en-US',
  role = 'owner',
  searchParams = '',
  pageOwner = false,
  workspacePermissionKeys = [],
  plan,
}: {
  deploymentEdition?: DeploymentEdition
  locale?: Locale
  role?: 'owner' | 'editor' | 'normal' | 'dataset_operator'
  searchParams?: string
  pageOwner?: boolean
  workspacePermissionKeys?: string[]
  plan?: GetWorkspacesCurrentSummaryResponse['plan']
} = {}) {
  const i18n = createInstance()
  await i18n.init({
    lng: locale,
    fallbackLng: 'en-US',
    resources: { 'en-US': { agentRoster, common, app, navigation } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: deploymentEdition },
    currentWorkspace: { role, id: '99999999-9999-4999-8999-999999999999', plan },
    accountProfile: { id: '11111111-1111-4111-8111-111111111111' },
    workspacePermissionKeys,
  })
  const { wrapper: UrlState, onUrlUpdate } = createNuqsTestWrapper({
    hasMemory: true,
    searchParams,
  })
  return {
    queryClient,
    onUrlUpdate,
    ui: (
      <QueryProvider>
        <UrlState>
          <I18nextProvider i18n={i18n}>
            <div className="flex h-screen flex-col">
              {pageOwner ? <RosterPage /> : <ExternalRoster guideDialog={createDialogHandle()} />}
            </div>
          </I18nextProvider>
        </UrlState>
      </QueryProvider>
    ),
  }
}

export function resetRoster(requests: RosterRequests) {
  requests.difyList.mockReset().mockResolvedValue({
    data: [],
    page: 1,
    limit: 30,
    total: 0,
    has_more: false,
    publication_counts: { drafts: 0, published: 0 },
  })
  server.assets = [
    createExternalAgentAsset({
      id: vendorId,
      name: 'Vendor Screening Agent',
      enabled: false,
      created_by: '33333333-3333-4333-8333-333333333333',
    }),
    createExternalAgentAsset(),
  ]
  requests.capabilities.mockReset().mockResolvedValue(createExternalAgentCapabilities())
  requests.list
    .mockReset()
    .mockImplementation(
      (input: Parameters<ConsoleClient['externalAgents']['get']>[0]): ExternalAgentListResponse => {
        const query = input?.query ?? {}
        const filtered = server.assets.filter(
          (asset) =>
            (!query.keyword || asset.name.toLowerCase().includes(query.keyword.toLowerCase())) &&
            (!query.connected_by_me || asset.created_by === '11111111-1111-4111-8111-111111111111'),
        )
        const matched = filtered.filter(
          (asset) => query.enabled === undefined || asset.enabled === query.enabled,
        )
        const page = query.page ?? 1
        const limit = query.limit ?? 20
        return {
          items: matched.slice((page - 1) * limit, page * limit),
          total: matched.length,
          enabled_count: filtered.filter((asset) => asset.enabled).length,
          disabled_count: filtered.filter((asset) => !asset.enabled).length,
          page,
          limit,
        }
      },
    )
  requests.detail
    .mockReset()
    .mockImplementation(
      ({ params }: Parameters<ConsoleClient['externalAgents']['byAgentId']['get']>[0]) => {
        const asset = server.assets.find((item) => item.id === params.agent_id)
        if (!asset) throw new ORPCError('not_found', { status: 404 })
        return createExternalAgentDetail({ asset })
      },
    )
  requests.references.mockReset().mockResolvedValue(createExternalAgentReferences())
  requests.info
    .mockReset()
    .mockImplementation(
      ({
        params,
        body,
      }: Parameters<ConsoleClient['externalAgents']['byAgentId']['info']['patch']>[0]) => {
        const current = server.assets.find((item) => item.id === params.agent_id)
        if (!current) throw new ORPCError('not_found', { status: 404 })
        const updated = {
          ...current,
          ...body.changes,
          metadata_revision: current.metadata_revision + 1,
        }
        server.assets = server.assets.map((item) => (item.id === updated.id ? updated : item))
        return updated
      },
    )
  requests.enabled
    .mockReset()
    .mockImplementation(
      ({
        params,
        body,
      }: Parameters<ConsoleClient['externalAgents']['byAgentId']['enabled']['put']>[0]) => {
        const current = server.assets.find((item) => item.id === params.agent_id)
        if (!current) throw new ORPCError('not_found', { status: 404 })
        const updated = { ...current, enabled: body.enabled }
        server.assets = server.assets.map((item) => (item.id === updated.id ? updated : item))
        return updated
      },
    )
  requests.remove
    .mockReset()
    .mockImplementation(
      ({ params }: Parameters<ConsoleClient['externalAgents']['byAgentId']['delete']>[0]) => {
        server.assets = server.assets.filter((item) => item.id !== params.agent_id)
      },
    )
}

export function setupRosterRequests() {
  const api = setupFakeApi({
    console: {
      agent: {
        get: () => ({
          data: [],
          page: 1,
          limit: 30,
          total: 0,
          has_more: false,
          publication_counts: { drafts: 0, published: 0 },
        }),
      },
      externalAgents: {
        get: () => ({
          items: [],
          page: 1,
          limit: 20,
          total: 0,
          enabled_count: 0,
          disabled_count: 0,
        }),
        capabilities: { get: () => createExternalAgentCapabilities() },
        byAgentId: {
          get: () => createExternalAgentDetail(),
          references: { get: () => createExternalAgentReferences() },
          info: { patch: () => createExternalAgentAsset() },
          enabled: { put: () => createExternalAgentAsset() },
          delete: () => undefined,
        },
      },
      tags: { get: () => [] },
    },
  })
  const requests = {
    get list() {
      return api.console.externalAgents.get
    },
    get capabilities() {
      return api.console.externalAgents.capabilities.get
    },
    get detail() {
      return api.console.externalAgents.byAgentId.get
    },
    get references() {
      return api.console.externalAgents.byAgentId.references.get
    },
    get info() {
      return api.console.externalAgents.byAgentId.info.patch
    },
    get enabled() {
      return api.console.externalAgents.byAgentId.enabled.put
    },
    get remove() {
      return api.console.externalAgents.byAgentId.delete
    },
    get difyList() {
      return api.console.agent.get
    },
  }
  beforeEach(() => resetRoster(requests))
  return requests
}

export async function renderExternalRoster(options?: Parameters<typeof createRosterFixture>[0]) {
  const fixture = await createRosterFixture(options)
  const { NavigationProvider } = createTestNavigation({
    url: `/agents${options?.searchParams ?? ''}`,
  })
  await page.viewport(1440, 900)
  const rendered = await render(<NavigationProvider>{fixture.ui}</NavigationProvider>)
  onTestFinished(async () => {
    await rendered.unmount()
    fixture.queryClient.clear()
  })
  return fixture
}
