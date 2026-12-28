import type { ExternalAgentDetailResponse } from '@dify/contracts/api/console/external-agents/types.gen'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import { toExternalAgentOverview } from '@/features/agent-v2/external-agent/model'
import { EditExternalAgentConnection } from '@/features/agent-v2/external-agent/overview/edit-connection'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import common from '@/i18n/locales/en-US/common.json'
import {
  createExternalAgentCapabilities,
  createExternalAgentDetail,
  createExternalAgentReferences,
} from '@/test/console/external-agents'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { render } from '@/test/render-with-router'
import { createExternalOperation, createExternalVerification } from './external-connection-fixture'

export const dialog = () => page.getByRole('dialog', { name: 'Edit connection', exact: true })
export const endpoint = () => dialog().getByRole('textbox', { name: 'A2A endpoint', exact: true })
export const token = () => dialog().getByLabelText('Token', { exact: true })
export const verify = () => dialog().getByRole('button', { name: 'Verify connection', exact: true })
export const comparison = () => dialog().getByRole('table')

export async function expectComparisonRow(
  label: string,
  yours: string | Record<string, unknown>,
  latest: string | Record<string, unknown>,
) {
  const row = comparison()
    .getByRole('row')
    .filter({
      has: page.getByRole('rowheader', { name: label, exact: true }),
    })
  for (const [index, expected] of [yours, latest].entries()) {
    const cell = row.getByRole('cell').nth(index)
    await expect.element(cell).toBeVisible()
    if (typeof expected === 'string') await expect.element(cell).toHaveTextContent(expected)
    else expect(JSON.parse(cell.element().textContent ?? '')).toEqual(expected)
  }
}

export const revision2 = '88888888-8888-4888-8888-888888888888'
export const revision3 = '77777777-7777-4777-8777-777777777777'

export function createEditConnectionFixture({ date }: { date?: string } = {}) {
  const server = { detail: createExternalAgentDetail() }
  const api = setupFakeApi({
    console: {
      externalAgents: {
        capabilities: { get: () => createExternalAgentCapabilities() },
        verify: { post: () => createExternalVerification() },
        byAgentId: {
          get: () => server.detail,
          connection: { put: () => createExternalOperation({ kind: 'connection' }) },
          references: { get: () => createExternalAgentReferences() },
        },
      },
    },
  })

  function requests() {
    const agents = api.console.externalAgents
    return {
      detail: agents.byAgentId.get,
      capabilities: agents.capabilities.get,
      verify: agents.verify.post,
      save: agents.byAgentId.connection.put,
      references: agents.byAgentId.references.get,
    }
  }

  beforeEach(({ onTestFinished }) => {
    server.detail = createExternalAgentDetail()
    if (date) {
      vi.useFakeTimers({ toFake: ['Date'] })
      vi.setSystemTime(new Date(date))
      onTestFinished(() => {
        vi.useRealTimers()
      })
    }
  })

  async function setup() {
    const i18n = createInstance()
    await i18n.init({
      lng: 'en-US',
      resources: { 'en-US': { agentRoster, common } },
      keySeparator: false,
      interpolation: { escapeValue: false },
    })
    const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper({
      currentWorkspace: { role: 'owner', plan: 'team' },
      accountProfile: { id: '11111111-1111-4111-8111-111111111111' },
    })
    onTestFinished(() => queryClient.clear())
    await render(
      <QueryProvider>
        <I18nextProvider i18n={i18n}>
          <div className="p-8">
            <EditExternalAgentConnection overview={toExternalAgentOverview(server.detail)} />
          </div>
        </I18nextProvider>
      </QueryProvider>,
    )
    const trigger = page.getByRole('button', { name: 'Edit connection', exact: true })
    await trigger.click()
    await expect.element(endpoint()).toHaveValue('https://agents.example.test/contract')
    return { trigger }
  }

  function advanceConnection(
    revision = revision2,
    name: string | null = 'Jamie Lee',
    overrides: Partial<ExternalAgentDetailResponse['connection']> = {},
  ) {
    server.detail = createExternalAgentDetail({
      connection: {
        ...server.detail.connection,
        revision_id: revision,
        endpoint: 'https://latest.example.test/agent',
        auth_type: 'none',
        has_credential: false,
        saved_at: '2026-11-20T10:18:00Z',
        saved_by: { id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', name },
        verified_at: '2026-11-20T09:00:00Z',
        ...overrides,
      },
    })
  }

  return { advanceConnection, requests, server, setup }
}
