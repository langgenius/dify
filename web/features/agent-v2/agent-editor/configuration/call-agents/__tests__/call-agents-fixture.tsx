import type {
  AgentCallCandidateRef,
  CallTargetCardResponse,
  CallTargetIdentity,
  CallTargetListItem,
} from '@dify/contracts/api/console/agent/types.gen'
import type { Locator } from 'vite-plus/test/browser'
import type { HeldRequest } from '@/test/fake-api'
import { zAgentAppComposerResponse } from '@dify/contracts/api/console/agent/zod.gen'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import agentV2 from '@/i18n/locales/en-US/agent-v-2.json'
import app from '@/i18n/locales/en-US/app.json'
import common from '@/i18n/locales/en-US/common.json'
import contacts from '@/i18n/locales/en-US/contacts.json'
import requestErrors from '@/i18n/locales/en-US/request-errors.json'
import workflowAgent from '@/i18n/locales/en-US/workflow-agent.json'
import jaRoster from '@/i18n/locales/ja-JP/agent-roster.json'
import zhRoster from '@/i18n/locales/zh-Hans/agent-roster.json'
import {
  createExternalAgentAsset,
  createExternalAgentCapabilities,
  createExternalAgentDetail,
} from '@/test/console/external-agents'
import { TEST_AGENT_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { networkError, setupFakeApi } from '@/test/fake-api'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createTestNavigation } from '@/test/navigation'
import { AgentCallAgents } from '..'
import { externalAgentConnection } from '../../../__tests__/external-agent-connection'

export const publishedAgent: CallTargetListItem = {
  target: { id: '11111111-1111-4111-8111-111111111112', kind: 'dify' },
  name: 'Published research agent',
  version_id: '11111111-1111-4111-8111-111111111113',
}
export const publishedAgentRole = 'Research'
export const unpublishedPrompt = 'Private draft instructions.'
export const publishedCard: CallTargetCardResponse = {
  target: publishedAgent.target,
  can_edit: true,
  card: {
    name: publishedAgent.name,
    description: 'Find sources and summarize the evidence.',
    version_id: publishedAgent.version_id,
    version: '7',
    input_modes: ['text/plain'],
    output_modes: ['text/plain'],
    inputs: [],
    skills: [
      {
        id: 'research',
        name: 'Source research',
        description: 'Find sources for a research topic.',
        input_modes: [],
        output_modes: [],
        examples: [],
      },
    ],
  },
}
export const externalAgent: CallTargetListItem = {
  target: { id: '22222222-2222-4222-8222-222222222222', kind: 'external' },
  name: 'Contract review agent',
  version_id: '33333333-3333-4333-8333-333333333333',
}
export const disabledAgent: CallTargetIdentity = {
  id: '44444444-4444-4444-8444-444444444444',
  kind: 'external',
}
export const disabledAgentName = 'Inactive support agent'
export const disconnectedAgent: CallTargetIdentity = {
  id: '55555555-5555-4555-8555-555555555555',
  kind: 'external',
}
export const disconnectedAgentName = 'Legacy shipping service'
const externalAgentNames = new Map([
  [externalAgent.target.id, externalAgent.name],
  [disabledAgent.id, disabledAgentName],
  [disconnectedAgent.id, disconnectedAgentName],
])
export const deletedAgent: CallTargetIdentity = {
  id: '66666666-6666-4666-8666-666666666666',
  kind: 'dify',
}
export const deletedAgentName = 'Delivery analyst'
export const candidates: AgentCallCandidateRef[] = [
  { agent_id: publishedAgent.target.id, kind: publishedAgent.target.kind },
  { agent_id: disabledAgent.id, kind: disabledAgent.kind },
]

export function setupCallAgentsApi() {
  return setupFakeApi({
    console: {
      agent: {
        inviteOptions: {
          get: () => ({
            data: [
              {
                id: publishedAgent.target.id,
                name: publishedAgent.name,
                role: publishedAgentRole,
                description: '',
                agent_kind: 'dify_agent',
                scope: 'roster',
                source: 'workflow',
                status: 'active',
              },
            ],
            has_more: false,
            page: 1,
            limit: 20,
            total: 1,
          }),
        },
        byAgentId: {
          get: ({ params }) => createAgentFixture({ id: params.agent_id, role: 'Planning' }),
          composer: {
            get: () =>
              zAgentAppComposerResponse.parse({
                variant: 'agent_app',
                active_config_is_published: false,
                active_config_snapshot: {
                  id: publishedAgent.version_id,
                  version: 7,
                  created_at: Date.UTC(2026, 10, 12, 12) / 1000,
                },
                save_options: [],
                agent: {
                  id: publishedAgent.target.id,
                  name: publishedAgent.name,
                  description: '',
                  scope: 'roster',
                  status: 'active',
                },
                agent_soul: { schema_version: 1, prompt: { system_prompt: unpublishedPrompt } },
              }),
            callAgents: {
              get: ({ query }) => ({
                items: [publishedAgent, externalAgent].filter(
                  (agent) => !query?.kind || agent.target.kind === query.kind,
                ),
                has_more: false,
                can_connect_external: true,
              }),
              references: {
                get: () => ({
                  items: [
                    { ...publishedAgent, state: 'available' },
                    { ...externalAgent, state: 'available' },
                    { target: disabledAgent, name: disabledAgentName, state: 'disabled' },
                    {
                      target: disconnectedAgent,
                      name: disconnectedAgentName,
                      state: 'not_connected',
                    },
                    { target: deletedAgent, name: deletedAgentName, state: 'deleted' },
                  ],
                }),
              },
              byKind: {
                byTargetId: {
                  card: {
                    get: ({ params }) =>
                      params.kind === 'external'
                        ? {
                            target: externalAgent.target,
                            can_edit: true,
                            card: {
                              ...publishedCard.card,
                              name: externalAgent.name,
                              version_id: externalAgent.version_id,
                              version: '1.0.0',
                              skills: publishedCard.card.skills.map((skill) => ({
                                ...skill,
                                name: 'Contract review',
                              })),
                            },
                          }
                        : publishedCard,
                  },
                },
              },
            },
          },
        },
      },
      externalAgents: {
        ...externalAgentConnection(externalAgent.target.id),
        capabilities: { get: () => createExternalAgentCapabilities() },
        byAgentId: {
          get: ({ params }) => {
            const asset = createExternalAgentAsset({
              id: params.agent_id,
              name: externalAgentNames.get(params.agent_id) ?? externalAgent.name,
              enabled: params.agent_id !== disabledAgent.id,
              ...(params.agent_id === disabledAgent.id && { description: '   ' }),
            })
            const detail = createExternalAgentDetail({ asset })
            return {
              ...detail,
              connection: {
                ...detail.connection,
                has_credential: params.agent_id !== disconnectedAgent.id,
              },
            }
          },
        },
      },
    },
  })
}

export async function retryTwiceByKeyboard<F>(retry: Locator, request: HeldRequest<F>) {
  await expect.element(retry).toBeVisible()
  retry.element().focus()
  await userEvent.keyboard('{Enter}')
  await request.arrived
  await expect.element(retry).toHaveAttribute('aria-disabled', 'true')
  await expect.element(retry).toHaveFocus()
  request.reject(networkError())
  await expect.element(retry).not.toHaveAttribute('aria-disabled', 'true')
  await expect.element(retry).toHaveFocus()
  await userEvent.keyboard('{Enter}')
}

export async function setup(
  savedCandidates: AgentCallCandidateRef[] = [],
  canReadReferences = true,
  placement: 'top' | 'bottom' = 'bottom',
) {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    fallbackLng: 'en-US',
    resources: {
      'en-US': { agentRoster, agentV2, app, common, contacts, requestErrors, workflowAgent },
      'ja-JP': { agentRoster: jaRoster },
      'zh-Hans': { agentRoster: zhRoster },
    },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper({
    currentWorkspace: { role: canReadReferences ? 'owner' : 'editor' },
    accountProfile: { id: '11111111-1111-4111-8111-111111111111' },
  })
  onTestFinished(() => queryClient.clear())
  const onAdd = vi.fn<(target: CallTargetIdentity) => Promise<boolean>>().mockResolvedValue(true)
  const onRemove = vi
    .fn<(target: AgentCallCandidateRef) => Promise<boolean>>()
    .mockResolvedValue(true)
  const onReplace = vi
    .fn<(previous: AgentCallCandidateRef, target: CallTargetIdentity) => Promise<boolean>>()
    .mockResolvedValue(true)
  const { NavigationProvider } = createTestNavigation()
  await render(
    <NavigationProvider>
      <QueryProvider>
        <I18nextProvider i18n={i18n}>
          <div
            className="w-120 p-8"
            style={{ paddingTop: placement === 'top' ? '80vh' : undefined }}
          >
            <AgentCallAgents
              agentId={TEST_AGENT_ID}
              candidates={savedCandidates}
              canReadReferences={canReadReferences}
              onAdd={canReadReferences ? onAdd : undefined}
              onRemove={canReadReferences ? onRemove : undefined}
              onReplace={canReadReferences ? onReplace : undefined}
            />
          </div>
        </I18nextProvider>
      </QueryProvider>
    </NavigationProvider>,
  )
  return {
    i18n,
    add: page.getByRole('button', { name: 'Add agent', exact: true }),
    picker: page.getByRole('dialog', { name: 'Select an agent', exact: true }),
    onAdd,
    onRemove,
    onReplace,
  }
}
