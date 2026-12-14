import type { AgentInviteOptionResponse } from '@dify/contracts/api/console/agent/types.gen'
import type { consoleClient } from '@/service/console'
import {
  createExternalAgentAsset,
  createExternalAgentCapabilities,
  createExternalAgentDetail,
} from '@/test/console/external-agents'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { createAgentFixture } from '@/test/fixtures/agent'

const workflowDifyAgent: AgentInviteOptionResponse = {
  id: '88888888-8888-4888-8888-888888888888',
  name: 'Research Agent',
  description: 'Researches public information.',
  role: 'Researcher',
  icon_type: 'emoji',
  icon: '🤖',
  icon_background: '#FFFFFF',
  active_config_snapshot_id: 'snapshot-1',
  active_config_is_published: false,
  hidden_app_backed: false,
  in_current_workflow_count: 0,
  is_in_current_workflow: false,
  published_node_reference_count: 0,
  published_reference_count: 0,
  agent_kind: 'dify_agent',
  scope: 'roster',
  source: 'workflow',
  status: 'active',
}

export const workflowExternalAgents = [
  createExternalAgentAsset(),
  createExternalAgentAsset({
    id: '44444444-4444-4444-8444-444444444444',
    name: 'Document Review Agent',
    role: 'Document review',
  }),
  createExternalAgentAsset({
    id: '55555555-5555-4555-8555-555555555555',
    name: 'Invoice Audit Agent',
    enabled: false,
  }),
]

function createWorkflowExternalResponses() {
  return {
    'apps.byAppId.trace.get': () => ({ enabled: false, tracing_provider: null }),
    'tags.get': () => [],
    'agent.inviteOptions.get': (
      input: Parameters<typeof consoleClient.agent.inviteOptions.get>[0],
    ) => {
      const keyword = input?.query?.keyword?.toLowerCase() ?? ''
      const data = [workflowDifyAgent].filter((agent) => agent.name.toLowerCase().includes(keyword))
      return { data, has_more: false, limit: 8, page: 1, total: data.length }
    },
    'agent.byAgentId.get': () =>
      createAgentFixture({ id: workflowDifyAgent.id, name: workflowDifyAgent.name }),
    'externalAgents.byAgentId.references.get': () => ({ apps: [], may_have_in_flight: false }),
    'workspaces.current.members.get': () => ({ accounts: [] }),
    'externalAgents.capabilities.get': () => createExternalAgentCapabilities(),
    'externalAgents.get': (input: Parameters<typeof consoleClient.externalAgents.get>[0]) => {
      const items = workflowExternalAgents.filter(
        (agent) =>
          !input?.query?.keyword ||
          agent.name.toLowerCase().includes(input.query.keyword.toLowerCase()),
      )
      return {
        items,
        total: items.length,
        enabled_count: items.filter((agent) => agent.enabled).length,
        disabled_count: items.filter((agent) => !agent.enabled).length,
        limit: input?.query?.limit ?? 20,
        page: input?.query?.page ?? 1,
      }
    },
    'externalAgents.byAgentId.get': (
      input: Parameters<typeof consoleClient.externalAgents.byAgentId.get>[0],
    ) => {
      const asset = workflowExternalAgents.find((agent) => agent.id === input.params.agent_id)
      if (!asset) throw apiError({ status: 404, message: 'Agent not found' })
      const detail = createExternalAgentDetail({ asset })
      if (asset.id === workflowExternalAgents[1]!.id) {
        detail.connection = {
          ...detail.connection,
          endpoint: 'https://agents.example.test/document',
          card: {
            name: asset.name,
            defaultInputModes: ['text/plain', 'application/pdf'],
            defaultOutputModes: ['text/plain'],
            skills: [
              {
                id: 'document-review',
                name: 'Document review',
                description: 'Review information in documents.',
                tags: ['Documents'],
                examples: [
                  'Review this document and summarize the information that needs attention.',
                ],
              },
            ],
          },
        }
      }
      return detail
    },
    'apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.get': () => {
      throw apiError({ status: 404, message: 'Agent not found' })
    },
  }
}

export const workflowPreviewAppId = '99999999-9999-4999-8999-999999999999'

type DraftApi = {
  save: typeof consoleClient.apps.byAppId.workflows.draft.post
  read: typeof consoleClient.apps.byAppId.workflows.draft.get
  rebind: typeof consoleClient.apps.byAppId.workflows.draft.externalAgentBindings.byNodeId.rebind.post
  createInline?: typeof consoleClient.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.put
}

export function setupWorkflowPreviewApi(draft: DraftApi) {
  const response = createWorkflowExternalResponses()
  return setupFakeApi({
    console: {
      apps: {
        byAppId: {
          trace: { get: response['apps.byAppId.trace.get'] },
          workflows: {
            draft: {
              post: draft.save,
              get: draft.read,
              externalAgentBindings: { byNodeId: { rebind: { post: draft.rebind } } },
              nodes: {
                byNodeId: {
                  lastRun: {
                    get: response['apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.get'],
                  },
                  agentComposer: {
                    put:
                      draft.createInline ??
                      (() => {
                        throw apiError({ status: 404, message: 'Composer not found' })
                      }),
                  },
                },
              },
            },
          },
        },
      },
      tags: { get: response['tags.get'] },
      agent: {
        inviteOptions: { get: response['agent.inviteOptions.get'] },
        byAgentId: {
          get: response['agent.byAgentId.get'],
          buildDraft: {
            get: () => {
              throw apiError({ status: 404, message: 'Draft not found' })
            },
          },
          difyctlPat: {
            get: () => ({ enabled: false }),
          },
        },
      },
      externalAgents: {
        get: response['externalAgents.get'],
        capabilities: { get: response['externalAgents.capabilities.get'] },
        byAgentId: {
          get: response['externalAgents.byAgentId.get'],
          references: { get: response['externalAgents.byAgentId.references.get'] },
        },
      },
      workspaces: {
        current: {
          members: { get: response['workspaces.current.members.get'] },
          agents: {
            byAgentId: {
              skills: { get: ({ params }) => ({ agent_id: params.agent_id, data: [] }) },
            },
          },
        },
      },
    },
  })
}
