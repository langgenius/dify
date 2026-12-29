import type {
  AgentSoulDifyToolConfig,
  DeclaredOutputConfig,
} from '@dify/contracts/api/console/apps/types.gen'
import type { GetFeaturesResponse } from '@dify/contracts/api/console/features/types.gen'
import type {
  BatchGetContactOptionsResponse,
  ToolProviderListResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { PluginsFromMarketplaceByInfoResponse } from '@dify/contracts/marketplace'
import type { ReactNode, RefObject } from 'react'
import type { ReactFlowInstance } from 'reactflow'
import type { AvailableNodesMetaData } from '../../hooks-store/store'
import type { CodeNodeType } from '../../nodes/code/types'
import type { HumanInputV2Recipient } from '../../nodes/human-input-v2/types'
import type { ToolNodeType } from '../../nodes/tool/types'
import type { CommonNodeType, Edge, Node } from '../../types'
import type { ChecklistItem } from '../use-checklist'
import { zWorkflowAgentComposerResponse } from '@dify/contracts/api/console/apps/zod.gen'
import { ORPCError } from '@orpc/client'
import { act, render, renderHook, screen, waitFor } from '@testing-library/react'
import { createRef, useImperativeHandle, useState } from 'react'
import ReactFlow, { ReactFlowProvider, useNodes, useNodesState, useReactFlow } from 'reactflow'
import { createAppUserAuthDraft } from '@/app/components/plugins/plugin-auth/app-user-auth/draft'
import { CollectionType } from '@/app/components/tools/types'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import { createExternalAgentWorkflowPreviewData } from '@/features/agent-v2/external-agent/workflow-preview/defaults'
import { consoleQuery } from '@/service/console'
import {
  createExternalAgentAsset,
  createExternalAgentCapabilities,
  createExternalAgentDetail,
} from '@/test/console/external-agents'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import {
  createConsoleQueryWrapper,
  seedFeatures,
  seedSystemFeatures,
} from '@/test/console/query-data'
import { createToolProviderFixture } from '@/test/console/tool-provider-fixture'
import { seedToolProviders } from '@/test/console/tool-providers'
import { createMarketplacePluginFixture } from '@/test/fixtures/plugin'
import {
  createEdge,
  createNode,
  createStartNode,
  createTriggerNode,
  resetFixtureCounters,
} from '../../__tests__/fixtures'
import { createTestWorkflowStore } from '../../__tests__/workflow-test-env'
import DatasetsDetailProvider from '../../datasets-detail-store/provider'
import { EditorResourceScope } from '../../editor-resource/provider'
import { createHooksStore, HooksStoreContext } from '../../hooks-store/store'
import { useWorkflowNodeCatalog } from '../../node-catalog'
import { CodeLanguage } from '../../nodes/code/types'
import { ComparisonOperator, LogicalOperator } from '../../nodes/if-else/types'
import llmDefault from '../../nodes/llm/default'
import { CUSTOM_NOTE_NODE } from '../../note-node/constants'
import { useStore, WorkflowContext } from '../../store/workflow'
import { BlockEnum, PromptRole, VarType } from '../../types'
import * as workflowUtils from '../../utils/workflow'
import { initialNodes } from '../../utils/workflow-init'
import {
  useChecklist,
  useChecklistBeforePublish,
  useWorkflowConnections,
  useWorkflowRunValidation,
} from '../use-checklist'
import { updateEdgeHoverState } from '../use-edges-interactions.helpers'

const mockHitlIm = vi.hoisted(() => ({ enabled: true }))
const resolveContacts = vi.hoisted(() => vi.fn<() => Promise<BatchGetContactOptionsResponse>>())
const resolveModelProvidersSummary = vi.hoisted(() =>
  vi.fn<() => Promise<{ data: { provider: string }[]; plugins: unknown[] }>>(),
)
const resolveFeatures = vi.hoisted(() => vi.fn<() => Promise<GetFeaturesResponse>>())
const getExternalAgentDetail = vi.hoisted(() => vi.fn<() => never>())

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'features.get': resolveFeatures,
      'externalAgents.byAgentId.get': getExternalAgentDetail,
      'workspaces.current.humanInput.v2.contactOptions.batch.get': resolveContacts,
      'workspaces.current.modelProviders.summary.get': resolveModelProvidersSummary as never,
    }),
  }
})

vi.mock('@/config', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/config')>()),
  get ENABLE_HITL_IM() {
    return mockHitlIm.enabled
  },
}))

const marketplace = vi.hoisted(() =>
  vi.fn<(input: unknown) => Promise<{ data: PluginsFromMarketplaceByInfoResponse }>>(),
)
vi.mock('@/service/marketplace', async (importOriginal) => {
  const { withMarketplaceResponses } = await import('@/test/marketplace-service')
  return withMarketplaceResponses(await importOriginal(), { pluginsByVersions: marketplace })
})

function createChecklistQueryClient(builtInTools: ToolProviderListResponse = []) {
  const { queryClient } = createConsoleQueryWrapper({ features: {} })
  seedModelProviderQueries(queryClient)
  seedToolProviders(queryClient, { builtInTools, customTools: [], workflowTools: [], mcpTools: [] })
  queryClient.setQueryData(consoleQuery.workspaces.current.agentProviders.get.queryKey(), [])
  queryClient.setQueryData(consoleQuery.workspaces.current.triggers.get.queryKey({ input: {} }), [])
  queryClient.setQueryData(consoleQuery.spec.schemaDefinitions.get.queryKey(), [])
  queryClient.setQueryData(
    consoleQuery.externalAgents.capabilities.get.queryKey(),
    createExternalAgentCapabilities({ input_file_modes: ['application/pdf'] }),
  )
  for (const asset of [
    createExternalAgentAsset(),
    createExternalAgentAsset({
      id: '44444444-4444-4444-8444-444444444444',
      name: 'Document Review Agent',
    }),
  ]) {
    const detail = createExternalAgentDetail({ asset })
    if (asset.id === createExternalAgentAsset().id)
      detail.connection = { ...detail.connection, card: { defaultInputModes: ['text/plain'] } }
    queryClient.setQueryData(
      consoleQuery.externalAgents.byAgentId.get.queryKey({
        input: { params: { agent_id: asset.id } },
      }),
      detail,
    )
  }
  return queryClient
}

type Graph = { nodes: Node[]; edges: Edge[] }
type ChecklistOptions = { queryClient?: ReturnType<typeof createChecklistQueryClient> }

function CatalogProvider({ children }: { children: ReactNode }) {
  const catalog = useWorkflowNodeCatalog()
  // The production catalog is mode-specific; the store types its map as every BlockEnum.
  const nodesMap = catalog.nodesMap as NonNullable<AvailableNodesMetaData['nodesMap']>
  const [store] = useState(() =>
    createHooksStore({
      availableNodesMetaData: {
        nodes: catalog.nodes.map((node) => nodesMap[node.metaData.type]),
        nodesMap,
      },
    }),
  )
  return <HooksStoreContext value={store}>{children}</HooksStoreContext>
}

function ControlledGraph({ nodes, edges }: Graph) {
  const [graphNodes, , onNodesChange] = useNodesState(nodes)
  return <ReactFlow nodes={graphNodes} defaultEdges={edges} onNodesChange={onNodesChange} />
}

function GraphApi({ graphRef }: { graphRef: RefObject<ReactFlowInstance | null> }) {
  const graph = useReactFlow()
  useImperativeHandle(graphRef, () => graph, [graph])
  return null
}

function setNodeAuthorization(
  graph: RefObject<ReactFlowInstance | null>,
  id: string,
  data: Partial<ToolNodeType>,
) {
  graph.current?.setNodes((nodes) =>
    nodes.map((node) => (node.id === id ? { ...node, data: { ...node.data, ...data } } : node)),
  )
}

function createChecklistWrapper({ nodes, edges }: Graph, options: ChecklistOptions = {}) {
  const queryClient = options.queryClient ?? createChecklistQueryClient()
  const { wrapper: QueryProvider } = createConsoleQueryWrapper({ queryClient })
  const store = createTestWorkflowStore({ nodes })
  const graph = createRef<ReactFlowInstance>()
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryProvider>
      <EditorResourceScope
        resource={{ kind: 'app', collaborationEnabled: false, appId: 'app-1', mode: 'workflow' }}
      >
        <WorkflowContext value={store}>
          <ReactFlowProvider>
            <CatalogProvider>
              <DatasetsDetailProvider nodes={nodes}>
                <ControlledGraph nodes={nodes} edges={edges} />
                <GraphApi graphRef={graph} />
                {children}
                <AppToaster timeout={0} />
              </DatasetsDetailProvider>
            </CatalogProvider>
          </ReactFlowProvider>
        </WorkflowContext>
      </EditorResourceScope>
    </QueryProvider>
  )
  return { wrapper, store, graph }
}

function renderChecklist(nodes: Node[], edges: Edge[], options: ChecklistOptions = {}) {
  const { wrapper, store, graph } = createChecklistWrapper({ nodes, edges }, options)
  return {
    ...renderHook(
      () => {
        const graphNodes = useNodes<CommonNodeType>()
        const connections = useWorkflowConnections()
        return useChecklist(graphNodes, connections).needWarningNodes
      },
      { wrapper },
    ),
    store,
    graph,
  }
}

beforeEach(() => {
  mockHitlIm.enabled = true
  getExternalAgentDetail.mockReset()
  resolveContacts.mockReset().mockResolvedValue({ data: [] })
  resolveFeatures.mockReset().mockRejectedValue(new Error('Unexpected features request'))
  resetFixtureCounters()
  marketplace.mockReset().mockImplementation((input) => {
    throw new Error(`Unexpected marketplace request: ${JSON.stringify(input)}`)
  })
})
afterEach(() => {
  act(() => toast.dismiss())
})

function createInputNode() {
  return createStartNode({ id: 'start', data: { variables: [] } })
}

function createCodeNode() {
  const data = {
    type: BlockEnum.Code,
    title: 'Code',
    desc: '',
    code_language: CodeLanguage.python3,
    code: 'def main():\n    return {"result": 1}',
    variables: [],
    outputs: { result: { type: VarType.number, children: null } },
  } satisfies CodeNodeType
  return createNode({ id: 'code', data })
}

function buildExternalAgentTaskGraph({
  agent = createExternalAgentAsset(),
  declaredOutputs,
  outputType,
}: {
  agent?: ReturnType<typeof createExternalAgentAsset>
  declaredOutputs?: DeclaredOutputConfig[]
  outputType?: VarType
} = {}) {
  const startNode = createInputNode()
  const sourceNode = createNode({
    id: 'source',
    data: {
      type: BlockEnum.Code,
      title: 'Source',
      desc: '',
      code_language: CodeLanguage.python3,
      code: 'def main():\n    return {}',
      variables: [],
      outputs: outputType === undefined ? {} : { attachment: { type: outputType, children: null } },
    } satisfies CodeNodeType,
  })
  const externalAgent = createNode({
    id: 'external-agent',
    data: {
      type: BlockEnum.Agent,
      title: agent.name,
      desc: '',
      ...createExternalAgentWorkflowPreviewData(agent),
      ...(declaredOutputs && { agent_declared_outputs: declaredOutputs }),
      agent_binding: {
        binding_type: 'roster_agent',
        agent_id: agent.id,
        binding_epoch: 'server-epoch',
      },
      agent_task: 'Review {{#source.attachment#}}',
    },
  })

  return {
    nodes: [startNode, sourceNode, externalAgent],
    edges: [
      createEdge({ source: startNode.id, target: sourceNode.id }),
      createEdge({ source: sourceNode.id, target: externalAgent.id }),
    ],
  }
}

function buildConnectedGraph() {
  const startNode = createInputNode()
  const codeNode = createCodeNode()
  const endNode = createNode({
    id: 'end',
    data: {
      type: BlockEnum.End,
      title: 'End',
      outputs: [{ variable: 'result', value_selector: ['code', 'result'] }],
    },
  })
  const nodes = [startNode, codeNode, endNode]
  const edges = [
    createEdge({ source: 'start', target: 'code' }),
    createEdge({ source: 'code', target: 'end' }),
  ]
  return { nodes, edges }
}

function buildLegacyAgentGraph() {
  const startNode = createInputNode()
  const agentNode = createNode({
    id: 'legacy-agent',
    data: {
      type: BlockEnum.Agent,
      title: 'Legacy Agent',
      agent_strategy_provider_name: 'provider',
      agent_strategy_name: 'strategy',
    },
  })

  return {
    nodes: [startNode, agentNode],
    edges: [createEdge({ source: 'start', target: 'legacy-agent' })],
  }
}

function buildInlineAgentGraph({
  difyTools = [],
  hasModel = true,
  hasMissingFile = false,
  hasMissingSkill = false,
}: {
  difyTools?: AgentSoulDifyToolConfig[]
  hasModel?: boolean
  hasMissingFile?: boolean
  hasMissingSkill?: boolean
}) {
  const queryClient = createChecklistQueryClient()
  const appId = 'app-1'
  const nodeId = 'inline-agent-node'
  queryClient.setQueryData(consoleQuery.workspaces.current.agentProviders.get.queryKey(), [])
  queryClient.setQueryData(
    consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.get.queryKey({
      input: {
        params: {
          app_id: appId,
          node_id: nodeId,
        },
      },
    }),
    zWorkflowAgentComposerResponse.parse({
      agent_soul: {
        model: hasModel
          ? {
              model_provider: 'langgenius/openai/openai',
              model: 'gpt-4o-mini',
              plugin_id: 'langgenius/openai',
            }
          : undefined,
        config_files: [
          { file_kind: 'upload_file', name: 'available.pdf' },
          ...(hasMissingFile
            ? [{ file_kind: 'upload_file', is_missing: true, name: 'missing.pdf' }]
            : []),
        ],
        config_skills: [
          { name: 'Available Skill' },
          ...(hasMissingSkill ? [{ is_missing: true, name: 'Missing Skill' }] : []),
        ],
        tools: {
          dify_tools: difyTools,
        },
      },
      node_job: {},
      save_options: [],
      soul_lock: { locked: false },
      variant: 'workflow',
    }),
  )

  const startNode = createInputNode()
  const agentNode = createNode({
    id: nodeId,
    data: {
      type: BlockEnum.AgentV2,
      title: 'Inline Agent',
      agent_node_kind: 'dify_agent',
      version: '2',
      agent_binding: {
        binding_type: 'inline_agent',
        agent_id: 'inline-agent-id',
        current_snapshot_id: 'snapshot-id',
      },
    },
  })

  return {
    edges: [createEdge({ source: 'start', target: nodeId })],
    nodeId,
    nodes: [startNode, agentNode],
    options: {
      queryClient,
    },
  }
}

const credentialRequiredProvider = createToolProviderFixture({
  id: 'google',
  name: 'google',
  label: { en_US: 'Google Tools' },
  team_credentials: {
    api_key: {
      label: { en_US: 'API Key' },
      required: true,
      type: 'secret-input',
      variable: 'api_key',
    },
  },
  is_team_authorization: false,
})

function buildUnauthorizedToolGraph(requiredForm?: 'llm' | 'form') {
  const provider = createToolProviderFixture({
    ...credentialRequiredProvider,
    allow_delete: true,
    tools: [
      {
        name: 'search',
        author: 'Google',
        label: { en_US: 'Search' },
        description: { en_US: 'Search repositories' },
        parameters: requiredForm
          ? [
              {
                name: 'query',
                label: { en_US: 'Query' },
                human_description: { en_US: 'Search query' },
                type: 'string',
                form: requiredForm,
                llm_description: 'Search query',
                required: true,
                multiple: false,
                default: '',
              },
            ]
          : [],
      },
    ],
  })
  return {
    nodes: [
      createInputNode(),
      createNode({
        id: 'tool',
        data: {
          type: BlockEnum.Tool,
          provider_type: CollectionType.builtIn,
          provider_id: 'google',
          provider_name: 'google',
          tool_name: 'search',
          tool_parameters: {},
          tool_configurations: {},
        },
      }),
    ],
    edges: [createEdge({ source: 'start', target: 'tool' })],
    options: { queryClient: createChecklistQueryClient([provider]) },
  }
}

const validAppUserDraft = {
  ...createAppUserAuthDraft({ canOAuth: false, canApiKey: true }),
  description: 'Find repositories',
}

const validAppUserAuth: Partial<ToolNodeType> = {
  credential_source: 'end_user',
  end_user_auth: { allowed_credential_types: ['api-key'], purpose: 'Find repositories' },
}

function buildReusableToolGraph(requiredForm?: 'llm' | 'form') {
  const graph = buildUnauthorizedToolGraph(requiredForm)
  const tool = graph.nodes.find((node) => node.id === 'tool')!
  return {
    ...graph,
    nodes: [
      ...graph.nodes.map((node) =>
        node.id === 'tool'
          ? {
              ...node,
              data: {
                ...node.data,
                title: 'Reuse consumer',
                credential_source: 'reuse_node',
                reuse_node_id: 'auth-source',
              },
            }
          : node,
      ),
      createNode({
        id: 'auth-source',
        data: { ...tool.data, title: 'Authorization source', ...validAppUserAuth },
      }),
    ],
    edges: [
      createEdge({ source: 'start', target: 'auth-source' }),
      createEdge({ source: 'auth-source', target: 'tool' }),
    ],
  }
}

describe('useChecklist', () => {
  it('recalculates reachability when connections change but skips hover updates', () => {
    const getValidTreeNodes = vi.spyOn(workflowUtils, 'getValidTreeNodes')
    onTestFinished(() => {
      getValidTreeNodes.mockRestore()
    })
    const { nodes, edges } = buildConnectedGraph()
    const { graph, result } = renderChecklist(nodes, edges)
    getValidTreeNodes.mockClear()

    act(() => graph.current!.setEdges(updateEdgeHoverState(edges, edges[0]!.id, true)))

    expect(getValidTreeNodes).not.toHaveBeenCalled()

    act(() => graph.current!.setEdges(edges.slice(0, -1)))

    expect(result.current).toContainEqual(expect.objectContaining({ id: 'end', unConnected: true }))
  })

  it.each([BlockEnum.TriggerSchedule, BlockEnum.TriggerWebhook, BlockEnum.TriggerPlugin])(
    'reports the App user authorization conflict on its Tool node with a %s trigger',
    (triggerType) => {
      const { nodes, edges, options } = buildUnauthorizedToolGraph()
      const { result, graph } = renderChecklist(
        [...nodes, createTriggerNode(triggerType)],
        edges,
        options,
      )
      act(() => setNodeAuthorization(graph, 'tool', validAppUserAuth))
      expect(result.current.find((item) => item.id === 'tool')?.errorMessages).toEqual([
        'workflow.errorMsg.endUserAuthWithTrigger',
      ])
    },
  )

  it('reports the trigger conflict alongside incomplete App user authorization', () => {
    const { nodes, edges, options } = buildUnauthorizedToolGraph()
    const { result, graph } = renderChecklist([...nodes, createTriggerNode()], edges, options)
    act(() =>
      setNodeAuthorization(graph, 'tool', {
        credential_source: 'end_user',
        end_user_auth: { allowed_credential_types: ['oauth2'], purpose: '' },
      }),
    )
    expect(result.current.find((item) => item.id === 'tool')?.errorMessages).toEqual(
      expect.arrayContaining([
        'workflow.errorMsg.endUserAuthWithTrigger',
        'plugin.auth.appUser.clientRequired',
        'plugin.auth.appUser.descriptionRequired',
      ]),
    )
  })

  it('attributes the trigger conflict to the App user source instead of its Reuse consumer', () => {
    const { nodes, edges, options } = buildReusableToolGraph()
    const { result } = renderChecklist([...nodes, createTriggerNode()], edges, options)
    expect(result.current.find((item) => item.id === 'auth-source')?.errorMessages).toEqual([
      'workflow.errorMsg.endUserAuthWithTrigger',
    ])
    expect(result.current.find((item) => item.id === 'tool')).toBeUndefined()
  })

  it('clears the conflict when authorization changes to Workspace or the trigger is removed', () => {
    const { nodes, edges, options } = buildUnauthorizedToolGraph()
    const { result, graph } = renderChecklist(
      [...nodes, createTriggerNode(BlockEnum.TriggerWebhook, { id: 'trigger' })],
      edges,
      options,
    )
    act(() => setNodeAuthorization(graph, 'tool', validAppUserAuth))
    expect(result.current.find((item) => item.id === 'tool')?.errorMessages).toContain(
      'workflow.errorMsg.endUserAuthWithTrigger',
    )
    act(() => setNodeAuthorization(graph, 'tool', { credential_source: 'workspace' }))
    expect(result.current.find((item) => item.id === 'tool')?.errorMessages).toEqual([
      'workflow.errorMsg.authRequired',
    ])
    act(() => setNodeAuthorization(graph, 'tool', validAppUserAuth))
    expect(result.current.find((item) => item.id === 'tool')?.errorMessages).toContain(
      'workflow.errorMsg.endUserAuthWithTrigger',
    )
    act(() => graph.current?.setNodes((current) => current.filter((node) => node.id !== 'trigger')))
    expect(result.current).toEqual([])
  })

  it('ignores trigger-shaped data on a non-execution note', () => {
    const { nodes, edges, options } = buildUnauthorizedToolGraph()
    const note = createTriggerNode(BlockEnum.TriggerWebhook, { type: CUSTOM_NOTE_NODE })
    const { result, graph } = renderChecklist([...nodes, note], edges, options)
    act(() => setNodeAuthorization(graph, 'tool', validAppUserAuth))
    expect(result.current).toEqual([])
  })

  it('reports live authorization errors only on the Reuse source', () => {
    const { nodes, edges, options } = buildReusableToolGraph()
    const { result, graph } = renderChecklist(nodes, edges, options)
    expect(result.current).toEqual([])
    act(() =>
      setNodeAuthorization(graph, 'auth-source', {
        ...validAppUserAuth,
        end_user_auth: { allowed_credential_types: ['api-key'], purpose: ' ' },
      }),
    )
    expect(result.current.find((item) => item.id === 'auth-source')?.errorMessages).toEqual([
      'plugin.auth.appUser.descriptionRequired',
    ])
    expect(result.current.find((item) => item.id === 'tool')).toBeUndefined()
    act(() =>
      setNodeAuthorization(graph, 'auth-source', {
        credential_source: 'workspace',
        end_user_auth: undefined,
      }),
    )
    expect(result.current.find((item) => item.id === 'auth-source')?.errorMessages).toEqual([
      'workflow.errorMsg.authRequired',
    ])
    expect(result.current.find((item) => item.id === 'tool')).toBeUndefined()
  })

  it.each(['llm', 'form'] as const)(
    'keeps the Reuse node own required %s field error while its source requires authorization',
    (requiredForm) => {
      const { nodes, edges, options } = buildReusableToolGraph(requiredForm)
      const { result, graph } = renderChecklist(nodes, edges, options)
      act(() =>
        setNodeAuthorization(graph, 'auth-source', {
          credential_source: 'workspace',
          end_user_auth: undefined,
        }),
      )
      expect(result.current.find((item) => item.id === 'tool')?.errorMessages).toEqual([
        'workflow.errorMsg.fieldRequired:{"field":"Query"}',
      ])
      expect(result.current.find((item) => item.id === 'auth-source')?.errorMessages).toContain(
        'workflow.errorMsg.authRequired',
      )
    },
  )

  it.each(['workspace', 'reuse_node'] as const)(
    'uses saved App user authorization errors and restores errors for %s',
    (credential_source) => {
      const { nodes, edges, options } = buildUnauthorizedToolGraph()
      const { result, graph } = renderChecklist(nodes, edges, options)
      expect(result.current.find((item) => item.id === 'tool')?.errorMessages).toEqual([
        'workflow.errorMsg.authRequired',
      ])
      act(() =>
        setNodeAuthorization(graph, 'tool', {
          credential_source: 'end_user',
          end_user_auth: { allowed_credential_types: ['oauth2', 'api-key'], purpose: '' },
        }),
      )
      expect(result.current.find((item) => item.id === 'tool')?.errorMessages).toEqual([
        'plugin.auth.appUser.clientRequired',
        'plugin.auth.appUser.descriptionRequired',
      ])
      act(() => setNodeAuthorization(graph, 'tool', validAppUserAuth))
      expect(result.current).toEqual([])
      act(() =>
        setNodeAuthorization(graph, 'tool', { credential_source, end_user_auth: undefined }),
      )
      expect(result.current.find((item) => item.id === 'tool')?.errorMessages).toEqual([
        credential_source === 'reuse_node'
          ? 'workflow.panel.selectReuseNode'
          : 'workflow.errorMsg.authRequired',
      ])
    },
  )

  it.each(['llm', 'form'] as const)(
    'keeps required tool %s fields in App user mode',
    (requiredForm) => {
      const { nodes, edges, options } = buildUnauthorizedToolGraph(requiredForm)
      const { result, graph } = renderChecklist(nodes, edges, options)
      act(() => setNodeAuthorization(graph, 'tool', validAppUserAuth))
      expect(result.current.find((item) => item.id === 'tool')?.errorMessages).toEqual([
        'workflow.errorMsg.fieldRequired:{"field":"Query"}',
      ])
    },
  )

  it('keeps the saved Workspace authorization while an inactive App user draft exists', () => {
    const { nodes, edges, options } = buildUnauthorizedToolGraph()
    const { result, store } = renderChecklist(nodes, edges, options)
    act(() => {
      store.getState().setNodeAppUserAuthDraft('tool', 'google', 'google', validAppUserDraft)
      store.getState().setNodeAuthorizationTab('tool', 'google', 'google', 'app-user-auth')
    })
    expect(result.current.find((item) => item.id === 'tool')?.errorMessages).toEqual([
      'workflow.errorMsg.authRequired',
    ])
  })

  it('updates App user checklist errors immediately after saved description edits', () => {
    const { nodes, edges, options } = buildUnauthorizedToolGraph()
    const { result, graph } = renderChecklist(nodes, edges, options)
    act(() =>
      setNodeAuthorization(graph, 'tool', {
        credential_source: 'end_user',
        end_user_auth: { allowed_credential_types: ['oauth2'], purpose: 'Find repositories' },
      }),
    )
    expect(result.current.find((item) => item.id === 'tool')?.errorMessages).toEqual([
      'plugin.auth.appUser.clientRequired',
    ])
    act(() =>
      setNodeAuthorization(graph, 'tool', {
        end_user_auth: { allowed_credential_types: ['oauth2'], purpose: ' ' },
      }),
    )
    expect(result.current.find((item) => item.id === 'tool')?.errorMessages).toEqual([
      'plugin.auth.appUser.clientRequired',
      'plugin.auth.appUser.descriptionRequired',
    ])
  })

  it('should return empty list when all nodes are valid and connected', async () => {
    const { nodes, edges } = buildConnectedGraph()

    const { result } = renderChecklist(nodes, edges)

    await waitFor(() => expect(result.current).toEqual([]))
  })

  it('should detect disconnected nodes', () => {
    const startNode = createInputNode()
    const codeNode = createCodeNode()
    const isolatedLlm = createNode({
      id: 'llm',
      data: { ...llmDefault.defaultValue, type: BlockEnum.LLM, title: 'LLM' },
    })

    const edges = [createEdge({ source: 'start', target: 'code' })]

    const { result } = renderChecklist([startNode, codeNode, isolatedLlm], edges)

    const warning = result.current.find((item: ChecklistItem) => item.id === 'llm')
    expect(warning).toBeDefined()
    expect(warning!.unConnected).toBe(true)
  })

  it('reports a missing model from the real LLM validator', () => {
    const startNode = createInputNode()
    const llmNode = createNode({
      id: 'llm',
      data: { ...llmDefault.defaultValue, type: BlockEnum.LLM, title: 'LLM' },
    })

    const edges = [createEdge({ source: 'start', target: 'llm' })]

    const { result } = renderChecklist([startNode, llmNode], edges)

    const warning = result.current.find((item: ChecklistItem) => item.id === 'llm')
    expect(warning).toBeDefined()
    expect(warning!.errorMessages).toContain(
      'workflow.errorMsg.fieldRequired:{"field":"workflow.errorMsg.fields.model"}',
    )
  })

  it('reports a default with the wrong item type on an existing External Agent output', () => {
    const { nodes, edges } = buildExternalAgentTaskGraph({
      outputType: VarType.string,
      declaredOutputs: [
        {
          name: 'scores',
          type: 'array',
          array_item: { type: 'number' },
          failure_strategy: { on_failure: 'default_value', default_value: ['x'] },
        },
      ],
    })
    const { result } = renderChecklist(nodes, edges)
    const warning = result.current.find((item) => item.id === 'external-agent')
    expect(warning?.errorMessages).toContain('agentRoster.external.workflow.outputUnsupported')
  })

  it('updates external agent task warnings when the agent or upstream outputs change', async () => {
    const graph = buildExternalAgentTaskGraph({ outputType: VarType.file })
    const { wrapper, graph: graphRef } = createChecklistWrapper(graph)
    const documentReview = createExternalAgentAsset({
      id: '44444444-4444-4444-8444-444444444444',
      name: 'Document Review Agent',
    })

    function ChecklistOutput() {
      const nodes = useNodes<CommonNodeType>()
      const connections = useWorkflowConnections()
      const { needWarningNodes } = useChecklist(nodes, connections)
      const warning = needWarningNodes.find((item) => item.id === 'external-agent')
      return (
        <output aria-label="External Agent checklist">
          {JSON.stringify(warning?.errorMessages)}
        </output>
      )
    }

    render(<ChecklistOutput />, { wrapper })

    const updateNodes = (nextGraph: Graph) => act(() => graphRef.current!.setNodes(nextGraph.nodes))

    await waitFor(() =>
      expect(screen.getByRole('status', { name: 'External Agent checklist' })).toHaveTextContent(
        JSON.stringify([
          'agentRoster.external.workflow.task.unsupportedType:{"variable":"attachment","type":"file"}',
        ]),
      ),
    )

    updateNodes(buildExternalAgentTaskGraph({ agent: documentReview, outputType: VarType.file }))

    await waitFor(() =>
      expect(screen.getByRole('status', { name: 'External Agent checklist' })).toHaveTextContent(
        '',
      ),
    )

    updateNodes(buildExternalAgentTaskGraph({ agent: documentReview, outputType: VarType.number }))

    await waitFor(() =>
      expect(screen.getByRole('status', { name: 'External Agent checklist' })).toHaveTextContent(
        JSON.stringify([
          'agentRoster.external.workflow.task.unsupportedType:{"variable":"attachment","type":"number"}',
        ]),
      ),
    )

    updateNodes(buildExternalAgentTaskGraph({ agent: documentReview }))

    await waitFor(() =>
      expect(screen.getByRole('status', { name: 'External Agent checklist' })).toHaveTextContent(
        JSON.stringify(['workflow.errorMsg.invalidVariable']),
      ),
    )
  })

  it.each([
    {
      data: { type: BlockEnum.QuestionClassifier, model: { provider: 'openai' } },
      field: 'workflow.nodes.questionClassifiers.inputVars',
    },
    {
      data: { type: BlockEnum.ParameterExtractor },
      field: 'workflow.nodes.parameterExtractor.inputVar',
    },
  ])('reports a missing input for an imported $data.type', ({ data, field }) => {
    const importedNode = createNode({ id: 'imported', data })
    const edges = [createEdge({ source: 'start', target: importedNode.id })]
    const nodes = initialNodes([createInputNode(), importedNode], edges)

    const { result } = renderChecklist(nodes, edges)

    const warning = result.current.find((item) => item.id === importedNode.id)
    expect(warning?.errorMessages).toContain(`workflow.errorMsg.fieldRequired:{"field":"${field}"}`)
  })

  it('reports an unavailable strategy for legacy Agent nodes', async () => {
    const { nodes, edges } = buildLegacyAgentGraph()

    const { result } = renderChecklist(nodes, edges)

    await waitFor(() =>
      expect(result.current).toEqual([
        expect.objectContaining({
          id: 'legacy-agent',
          errorMessages: ['workflow.nodes.agent.checkList.strategyNotSelected'],
        }),
      ]),
    )
  })

  it.each([
    {
      errorMessage: 'agentV2.agentDetail.configure.files.missing',
      hasMissingFile: true,
      hasMissingSkill: false,
      referenceType: 'file',
    },
    {
      errorMessage: 'agentV2.agentDetail.configure.skills.missing',
      hasMissingFile: false,
      hasMissingSkill: true,
      referenceType: 'skill',
    },
  ])('should report a missing $referenceType reference from inline agents', async (scenario) => {
    const { edges, nodeId, nodes, options } = buildInlineAgentGraph(scenario)
    const { result } = renderChecklist(nodes, edges, options)

    await waitFor(() => {
      expect(result.current).toEqual([
        expect.objectContaining({
          id: nodeId,
          errorMessages: [scenario.errorMessage],
          openInlineAgentPanel: true,
        }),
      ])
    })
  })

  it('should report a missing model from inline agents and open their configuration panel', async () => {
    const { edges, nodeId, nodes, options } = buildInlineAgentGraph({ hasModel: false })
    const { result } = renderChecklist(nodes, edges, options)

    await waitFor(() => {
      expect(result.current).toEqual([
        expect.objectContaining({
          id: nodeId,
          errorMessages: ['workflow.nodes.agent.modelNotSelected'],
          openInlineAgentPanel: true,
        }),
      ])
    })
  })

  it('should not report available file and skill references from inline agents', () => {
    const { edges, nodes, options } = buildInlineAgentGraph({
      hasMissingFile: false,
      hasMissingSkill: false,
    })
    const { result } = renderChecklist(nodes, edges, options)

    expect(result.current).toEqual([])
  })

  it('should report uninstalled tools from inline agents and open their configuration panel', async () => {
    marketplace.mockResolvedValue({
      data: {
        list: [
          {
            plugin: createMarketplacePluginFixture({
              org: 'langgenius',
              name: 'jina_tool',
              plugin_id: 'langgenius/jina_tool',
              label: { en_US: 'Jina' },
            }),
            version: {
              plugin_name: 'jina_tool',
              plugin_org: 'langgenius',
              unique_identifier: 'langgenius/jina_tool:1.0.0',
            },
          },
        ],
      },
    })
    const { edges, nodeId, nodes, options } = buildInlineAgentGraph({
      difyTools: [
        {
          credential_type: 'unauthorized',
          plugin_id: 'langgenius/jina_tool',
          provider: 'langgenius/jina_tool/jina',
          provider_id: 'langgenius/jina_tool/jina',
          provider_type: 'plugin',
          tool_name: 'search',
        },
      ],
    })
    const { result } = renderChecklist(nodes, edges, options)

    await waitFor(() => {
      expect(result.current).toEqual([
        expect.objectContaining({
          id: nodeId,
          errorMessages: ['workflow.nodes.agent.toolNotInstallTooltip:{"tool":"Jina"}'],
          openInlineAgentPanel: true,
        }),
      ])
    })
  })

  it('should report unauthorized tools from inline agents and open their configuration panel', async () => {
    const { edges, nodeId, nodes, options } = buildInlineAgentGraph({
      difyTools: [
        {
          credential_type: 'unauthorized',
          provider: 'google',
          provider_id: 'google',
          provider_type: 'builtin',
          tool_name: 'search',
        },
      ],
    })
    seedToolProviders(options.queryClient, { builtInTools: [credentialRequiredProvider] })
    const { result } = renderChecklist(nodes, edges, options)

    await waitFor(() => {
      expect(result.current).toEqual([
        expect.objectContaining({
          id: nodeId,
          errorMessages: ['workflow.nodes.agent.toolNotAuthorizedTooltip:{"tool":"Google Tools"}'],
          openInlineAgentPanel: true,
        }),
      ])
    })
  })

  it('should report missing start node in workflow mode', () => {
    const codeNode = createCodeNode()

    const { result } = renderChecklist([codeNode], [])

    const startRequired = result.current.find(
      (item: ChecklistItem) => item.id === 'start-node-required',
    )
    expect(startRequired).toBeDefined()
    expect(startRequired!.canNavigate).toBe(false)
  })

  it('should not report the global missing start node item when a start placeholder is present', () => {
    const placeholderNode = createNode({
      id: 'start-placeholder',
      data: { type: BlockEnum.StartPlaceholder, title: 'Workflow start' },
    })

    const { result } = renderChecklist([placeholderNode], [])

    expect(
      result.current.find((item: ChecklistItem) => item.id === 'start-node-required'),
    ).toBeUndefined()
    expect(result.current).toEqual([
      expect.objectContaining({
        id: 'start-placeholder',
        type: BlockEnum.StartPlaceholder,
        unConnected: false,
        errorMessages: ['workflow.nodes.startPlaceholder.validationRequired'],
      }),
    ])
  })

  it('should detect plugin not installed', async () => {
    const startNode = createInputNode()
    const toolNode = createNode({
      id: 'tool',
      data: {
        type: BlockEnum.Tool,
        tool_parameters: {},
        title: 'My Tool',
        provider_type: CollectionType.builtIn,
        provider_id: 'missing-provider',
        plugin_unique_identifier: 'plugin/tool@0.0.1',
      },
    })

    const edges = [createEdge({ source: 'start', target: 'tool' })]

    const { result } = renderChecklist([startNode, toolNode], edges)

    await waitFor(() =>
      expect(result.current.find((item: ChecklistItem) => item.id === 'tool')).toBeDefined(),
    )
    const warning = result.current.find((item: ChecklistItem) => item.id === 'tool')
    expect(warning).toBeDefined()
    expect(warning!.canNavigate).toBe(false)
    expect(warning!.disableGoTo).toBe(true)
    expect(warning!.isPluginMissing).toBe(true)
    expect(warning!.pluginUniqueIdentifier).toBe('plugin/tool@0.0.1')
    expect(warning!.errorMessages).toContain('workflow.nodes.common.pluginNotInstalled')
  })

  it('should not flag start nodes as unconnected', () => {
    const startNode = createInputNode()
    const codeNode = createCodeNode()

    const { result } = renderChecklist([startNode, codeNode], [])

    const startWarning = result.current.find((item: ChecklistItem) => item.id === 'start')
    expect(startWarning).toBeUndefined()
  })

  it('should report configure model errors when an llm model provider plugin is missing', () => {
    const startNode = createInputNode()
    const llmNode = createNode({
      id: 'llm',
      data: {
        ...llmDefault.defaultValue,
        type: BlockEnum.LLM,
        title: 'LLM',
        model: {
          provider: 'langgenius/openai/openai',
          name: 'gpt-4o-mini',
          mode: 'chat',
          completion_params: {},
        },
      },
    })

    const edges = [createEdge({ source: 'start', target: 'llm' })]

    const { result } = renderChecklist([startNode, llmNode], edges)

    const warning = result.current.find((item: ChecklistItem) => item.id === 'llm')
    expect(warning).toBeDefined()
    expect(warning!.errorMessages).toContain('workflow.errorMsg.configureModel')
    expect(warning!.canNavigate).toBe(true)
  })

  it('should accumulate validation and invalid variable errors for the same node', () => {
    const startNode = createInputNode()
    const llmNode = createNode({
      id: 'llm',
      data: {
        ...llmDefault.defaultValue,
        type: BlockEnum.LLM,
        title: 'LLM',
        prompt_template: [{ role: PromptRole.user, text: '{{#start.missingVar#}}' }],
      },
    })

    const edges = [createEdge({ source: 'start', target: 'llm' })]

    const { result } = renderChecklist([startNode, llmNode], edges)

    const warning = result.current.find((item: ChecklistItem) => item.id === 'llm')
    expect(warning).toBeDefined()
    expect(warning!.errorMessages).toEqual([
      'workflow.errorMsg.fieldRequired:{"field":"workflow.errorMsg.fields.model"}',
      'workflow.errorMsg.invalidVariable',
    ])
  })

  it('should detect duplicate output variables across end nodes', () => {
    const startNode = createInputNode()
    const firstEndNode = createNode({
      id: 'end-1',
      data: {
        type: BlockEnum.End,
        title: 'Output 1',
        outputs: [{ variable: 'workflow_id', value_selector: ['sys', 'workflow_id'] }],
      },
    })
    const secondEndNode = createNode({
      id: 'end-2',
      data: {
        type: BlockEnum.End,
        title: 'Output 2',
        outputs: [{ variable: 'workflow_id', value_selector: ['sys', 'workflow_id'] }],
      },
    })

    const edges = [
      createEdge({ source: 'start', target: 'end-1' }),
      createEdge({ source: 'start', target: 'end-2' }),
    ]

    const { result } = renderChecklist([startNode, firstEndNode, secondEndNode], edges)

    const firstWarning = result.current.find((item: ChecklistItem) => item.id === 'end-1')
    const secondWarning = result.current.find((item: ChecklistItem) => item.id === 'end-2')

    expect(
      firstWarning?.errorMessages.some((message) => message.includes('duplicateOutputVariable')),
    ).toBe(true)
    expect(
      secondWarning?.errorMessages.some((message) => message.includes('duplicateOutputVariable')),
    ).toBe(true)
  })

  it('publishes checklist errors to a sibling store consumer', async () => {
    const { nodes } = buildConnectedGraph()
    function Operator() {
      const checklistItems = useStore((state) => state.checklistItems)
      return (
        <output aria-label="Workflow warnings">
          {checklistItems.map((item) => item.title).join(', ')}
        </output>
      )
    }
    function WorkflowChecklist() {
      useChecklist(nodes, useWorkflowConnections())
      return null
    }
    const { wrapper } = createChecklistWrapper({ nodes, edges: [] })
    render(
      <>
        <Operator />
        <WorkflowChecklist />
      </>,
      { wrapper },
    )
    expect(await screen.findByRole('status', { name: 'Workflow warnings' })).toHaveTextContent(
      'Code, End',
    )
  })
})

describe('useChecklistBeforePublish', () => {
  it('allows publishing after the workspace depth limit increases beyond the cached limit', async () => {
    const queryClient = createChecklistQueryClient()
    seedSystemFeatures(queryClient, { deployment_edition: 'CLOUD' })
    seedFeatures(queryClient, { workflow_max_tree_depth: 2 })
    resolveFeatures.mockResolvedValue(createFeaturesFixture({ workflow_max_tree_depth: 3 }))
    const { nodes, edges } = buildConnectedGraph()
    const { wrapper } = createChecklistWrapper(
      { nodes: initialNodes(nodes, edges), edges },
      { queryClient },
    )
    const { result } = renderHook(() => useChecklistBeforePublish(), { wrapper })

    await act(async () => expect(await result.current.handleCheckBeforePublish()).toBe(true))
  })

  it('redirects an over-limit Cloud draft to the Checklist while still allowing Test Run', async () => {
    const queryClient = createChecklistQueryClient()
    seedSystemFeatures(queryClient, { deployment_edition: 'CLOUD' })
    resolveFeatures.mockResolvedValue(seedFeatures(queryClient, { workflow_max_tree_depth: 2 }))
    const { nodes, edges } = buildConnectedGraph()
    const { wrapper } = createChecklistWrapper(
      { nodes: initialNodes(nodes, edges), edges },
      { queryClient },
    )
    const openChecklist = vi.fn()
    const { result } = renderHook(
      () => ({
        run: useWorkflowRunValidation(),
        publish: useChecklistBeforePublish({ onCloudDepthLimitExceeded: openChecklist }),
      }),
      { wrapper },
    )

    expect(result.current.run.validateBeforeRun()).toBe(true)
    await act(async () =>
      expect(await result.current.publish.handleCheckBeforePublish()).toBe(false),
    )
    expect(openChecklist).toHaveBeenCalledOnce()
    expect(screen.queryByText(/workflow\.common\.maxTreeDepth/)).not.toBeInTheDocument()
  })

  it.each([
    {
      edition: 'CLOUD',
      depthLimit: 2,
      expectedError: 'workflow.common.maxTreeDepth:{"depth":2}',
    },
    {
      edition: 'CLOUD',
      depthLimit: null,
      expectedError: 'requestErrors.generic.unknown',
    },
  ] as const)(
    'blocks publishing a three-node branch on $edition when workspace depth is $depthLimit',
    async ({ edition, depthLimit, expectedError }) => {
      const queryClient = createChecklistQueryClient()
      seedSystemFeatures(queryClient, { deployment_edition: edition })
      resolveFeatures.mockResolvedValue(
        seedFeatures(queryClient, { workflow_max_tree_depth: depthLimit }),
      )
      const { nodes, edges } = buildConnectedGraph()
      const { wrapper } = createChecklistWrapper(
        { nodes: initialNodes(nodes, edges), edges },
        { queryClient },
      )
      const { result } = renderHook(() => useChecklistBeforePublish(), { wrapper })

      await act(async () => expect(await result.current.handleCheckBeforePublish()).toBe(false))
      expect(screen.getByText(expectedError)).toBeVisible()
    },
  )

  it.each([
    { edition: 'CLOUD', depthLimit: 3 },
    { edition: 'COMMUNITY', depthLimit: null },
  ] as const)(
    'allows publishing a three-node branch on $edition when workspace depth is $depthLimit',
    async ({ edition, depthLimit }) => {
      const queryClient = createChecklistQueryClient()
      seedSystemFeatures(queryClient, { deployment_edition: edition })
      resolveFeatures.mockResolvedValue(
        seedFeatures(queryClient, { workflow_max_tree_depth: depthLimit }),
      )
      const { nodes, edges } = buildConnectedGraph()
      const { wrapper } = createChecklistWrapper(
        { nodes: initialNodes(nodes, edges), edges },
        { queryClient },
      )
      const { result } = renderHook(() => useChecklistBeforePublish(), { wrapper })

      await act(async () => expect(await result.current.handleCheckBeforePublish()).toBe(true))
      expect(screen.queryByText(/workflow\.common\.maxTreeDepth/)).not.toBeInTheDocument()
    },
  )

  it('blocks publishing with the trigger conflict on the App user authorization source', async () => {
    const { nodes, edges, options } = buildReusableToolGraph()
    const { wrapper } = createChecklistWrapper(
      {
        nodes: [
          ...nodes,
          createTriggerNode(BlockEnum.TriggerWebhook, {
            id: 'trigger',
            data: { webhook_url: 'https://example.com/webhook' },
          }),
        ],
        edges: [...edges, createEdge({ source: 'trigger', target: 'auth-source' })],
      },
      options,
    )
    const { result } = renderHook(() => useChecklistBeforePublish(), { wrapper })
    await act(async () => expect(await result.current.handleCheckBeforePublish()).toBe(false))
    expect(
      screen.getByText('[Authorization source] workflow.errorMsg.endUserAuthWithTrigger'),
    ).toBeVisible()
    expect(
      screen.queryByText('[Reuse consumer] workflow.errorMsg.endUserAuthWithTrigger'),
    ).not.toBeInTheDocument()
  })

  it('rejects a deleted Reuse source using the current graph and shows a Reuse error', async () => {
    const { nodes, edges, options } = buildUnauthorizedToolGraph()
    const { wrapper, graph } = createChecklistWrapper({ nodes, edges }, options)
    const { result } = renderHook(
      () => {
        const nodes = useNodes<CommonNodeType>()
        const connections = useWorkflowConnections()
        const { needWarningNodes: warnings } = useChecklist(nodes, connections)
        return { warnings, ...useChecklistBeforePublish() }
      },
      { wrapper },
    )
    act(() =>
      setNodeAuthorization(graph, 'tool', {
        credential_source: 'reuse_node',
        reuse_node_id: 'removed',
      }),
    )
    expect(result.current.warnings.find((item) => item.id === 'tool')?.errorMessages).toEqual([
      'workflow.panel.selectReuseNode',
    ])
    await act(async () => expect(await result.current.handleCheckBeforePublish()).toBe(false))
    expect(screen.getByText(/workflow.panel.selectReuseNode/)).toBeVisible()
  })

  it('blocks publishing on the source authorization error without attributing it to the Reuse node', async () => {
    const { nodes, edges, options } = buildReusableToolGraph()
    const { wrapper, graph } = createChecklistWrapper({ nodes, edges }, options)
    const { result } = renderHook(() => useChecklistBeforePublish(), { wrapper })
    await act(async () => expect(await result.current.handleCheckBeforePublish()).toBe(true))
    act(() =>
      setNodeAuthorization(graph, 'auth-source', {
        credential_source: 'workspace',
        end_user_auth: undefined,
      }),
    )
    await act(async () => expect(await result.current.handleCheckBeforePublish()).toBe(false))
    expect(screen.getByText('[Authorization source] workflow.errorMsg.authRequired')).toBeVisible()
    expect(
      screen.queryByText('[Reuse consumer] workflow.errorMsg.authRequired'),
    ).not.toBeInTheDocument()
  })

  // spec: credential-management/workflow-checklist-identifies-missing-test-run-connections
  it('allows publishing valid App user authorization without a test connection', async () => {
    const { nodes, edges, options } = buildUnauthorizedToolGraph()
    const { wrapper, graph } = createChecklistWrapper({ nodes, edges }, options)
    const { result } = renderHook(
      () => {
        const { needWarningNodes } = useChecklist(
          useNodes<CommonNodeType>(),
          useWorkflowConnections(),
        )
        return useChecklistBeforePublish({ hasUnresolvedItems: needWarningNodes.length > 0 })
      },
      { wrapper },
    )
    act(() => setNodeAuthorization(graph, 'tool', validAppUserAuth))
    await act(async () => expect(await result.current.handleCheckBeforePublish()).toBe(true))
  })

  it.each([
    { name: 'ELSE-only', cases: [], sourceHandle: 'false', canPublish: true },
    {
      name: 'unconfigured IF',
      cases: [{ case_id: 'true', logical_operator: LogicalOperator.and, conditions: [] }],
      sourceHandle: 'true',
      canPublish: false,
    },
  ])('validates an imported $name branch', async ({ cases, sourceHandle, canPublish }) => {
    const { nodes } = buildConnectedGraph()
    const branch = createNode({ id: 'branch', data: { type: BlockEnum.IfElse, cases } })
    const edges = [
      createEdge({ source: 'start', target: 'code' }),
      createEdge({ source: 'code', target: branch.id }),
      createEdge({ source: branch.id, sourceHandle, target: 'end' }),
    ]
    const { wrapper } = createChecklistWrapper({
      nodes: initialNodes([...nodes, branch], edges),
      edges,
    })
    const { result } = renderHook(() => useChecklistBeforePublish(), { wrapper })

    await act(async () => {
      expect(await result.current.handleCheckBeforePublish()).toBe(canPublish)
    })
  })

  it('reports a missing ELSE outlet on the canvas and blocks publishing', async () => {
    const { nodes } = buildConnectedGraph()
    const branch = createNode({
      id: 'branch',
      data: {
        type: BlockEnum.IfElse,
        _targetBranches: [{ id: 'true', name: 'IF' }],
        cases: [
          {
            case_id: 'true',
            logical_operator: LogicalOperator.and,
            conditions: [
              {
                id: 'condition',
                varType: VarType.number,
                variable_selector: ['code', 'result'],
                comparison_operator: ComparisonOperator.equal,
                value: '1',
              },
            ],
          },
        ],
      },
    })
    const edges = [
      createEdge({ source: 'start', target: 'code' }),
      createEdge({ source: 'code', target: branch.id }),
      createEdge({ source: branch.id, sourceHandle: 'true', target: 'end' }),
    ]
    const { wrapper } = createChecklistWrapper({ nodes: [...nodes, branch], edges })
    const { result } = renderHook(
      () => ({ run: useWorkflowRunValidation(), publish: useChecklistBeforePublish() }),
      { wrapper },
    )

    const warning = result.current.run.warningNodes.find((item) => item.id === branch.id)
    expect(warning).toMatchObject({
      errorMessages: expect.arrayContaining(['workflow.errorMsg.fieldRequired:{"field":"ELSE"}']),
    })
    await act(async () => {
      expect(await result.current.publish.handleCheckBeforePublish()).toBe(false)
    })
  })

  // spec: agent-v2-workflow-execution/correct-an-unsupported-task-reference
  it('blocks preview and publication of unsupported built-in Agent task variables', async () => {
    const data = {
      type: BlockEnum.Agent,
      agent_node_kind: 'dify_agent',
      version: '2',
      agent_binding: { binding_type: 'roster_agent', agent_id: 'agent-1' },
      agent_task: 'Review {{#sys.user_id#}}',
    }
    const { wrapper } = createChecklistWrapper({
      nodes: [createInputNode(), createNode({ id: 'agent', data })],
      edges: [createEdge({ source: 'start', target: 'agent' })],
    })
    const { result } = renderHook(
      () => ({ run: useWorkflowRunValidation(), publish: useChecklistBeforePublish() }),
      { wrapper },
    )
    const error = 'workflow.nodes.agent.task.unsupportedVariables:{"variables":"sys.user_id"}'
    expect(
      result.current.run.warningNodes.find((item) => item.id === 'agent')?.errorMessages,
    ).toEqual([error])
    await act(async () => {
      expect(result.current.run.validateBeforeRun()).toBe(false)
      expect(await result.current.publish.handleCheckBeforePublish()).toBe(false)
    })
    expect(await screen.findByText(`[Node agent] ${error}`)).toBeVisible()
  })

  it('rejects an invalid legacy Agent using the real catalog and graph', async () => {
    const graph = buildLegacyAgentGraph()
    const { wrapper } = createChecklistWrapper(graph)
    const { result } = renderHook(() => useChecklistBeforePublish(), { wrapper })
    await act(async () => {
      expect(await result.current.handleCheckBeforePublish()).toBe(false)
    })
  })
})

describe('useWorkflowRunValidation', () => {
  it('blocks an unconnected external agent with an empty task before running and publishing', async () => {
    const graph = buildConnectedGraph()
    const preview = createNode({
      id: 'external-preview',
      data: {
        type: BlockEnum.Agent,
        title: 'External Agent',
        ...createExternalAgentWorkflowPreviewData(createExternalAgentAsset()),
      },
    })
    const { wrapper } = createChecklistWrapper({
      nodes: [...graph.nodes, preview],
      edges: [
        createEdge({ source: 'start', target: preview.id }),
        createEdge({ source: preview.id, target: 'code' }),
        createEdge({ source: 'code', target: 'end' }),
      ],
    })
    const { result } = renderHook(
      () => ({
        nodes: useNodes<CommonNodeType>(),
        run: useWorkflowRunValidation(),
        publish: useChecklistBeforePublish(),
      }),
      { wrapper },
    )

    expect(result.current.run.warningNodes).toContainEqual(
      expect.objectContaining({
        id: preview.id,
        errorMessages: expect.arrayContaining([
          'agentRoster.external.workflow.unconnected',
          'workflow.errorMsg.fieldRequired:{"field":"workflowAgent.nodes.agent.task.label"}',
        ]),
        canNavigate: true,
      }),
    )
    act(() => {
      expect(result.current.run.validateBeforeRun()).toBe(false)
    })
    await act(async () => {
      expect(await result.current.publish.handleCheckBeforePublish()).toBe(false)
    })
    expect(result.current.nodes.find((node) => node.id === preview.id)?.data.selected).toBe(true)
    expect(
      await screen.findByText(`[${preview.data.title}] agentRoster.external.workflow.unconnected`),
    ).toBeVisible()
  })

  it.each([
    { status: 404, message: 'unconnected' },
    { status: 403, message: 'detailUnavailable' },
  ])(
    'shows $message in the Checklist and blocks publication after an Agent detail $status',
    async ({ status, message }) => {
      getExternalAgentDetail.mockImplementation(() => {
        throw new ORPCError('HTTP_ERROR', { status })
      })
      const graph = buildExternalAgentTaskGraph({
        agent: createExternalAgentAsset({ id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa' }),
        outputType: VarType.string,
      })
      const { wrapper } = createChecklistWrapper(graph)
      const { result } = renderHook(
        () => ({ run: useWorkflowRunValidation(), publish: useChecklistBeforePublish() }),
        { wrapper },
      )

      const warning = `agentRoster.external.workflow.${message}`
      await waitFor(() =>
        expect(result.current.run.warningNodes).toContainEqual(
          expect.objectContaining({ id: 'external-agent', errorMessages: [warning] }),
        ),
      )
      await act(async () => {
        expect(await result.current.publish.handleCheckBeforePublish()).toBe(false)
      })
      const node = graph.nodes.find((node) => node.id === 'external-agent')!
      expect(await screen.findByText(`[${node.data.title}] ${warning}`)).toBeVisible()
    },
  )

  it('blocks a run with disconnected nodes and explains why', async () => {
    const { nodes } = buildConnectedGraph()
    const { wrapper } = createChecklistWrapper({ nodes, edges: [] })
    const { result } = renderHook(() => useWorkflowRunValidation(), { wrapper })
    expect(result.current.hasValidationErrors).toBe(true)
    expect(result.current.warningNodes).toEqual(
      expect.arrayContaining([expect.objectContaining({ unConnected: true })]),
    )
    act(() => {
      expect(result.current.validateBeforeRun()).toBe(false)
    })
    expect(await screen.findByText('workflow.panel.checklistTip')).toBeVisible()
  })

  it('allows a connected graph with valid configuration and resolved output variables', () => {
    const { wrapper } = createChecklistWrapper(buildConnectedGraph())
    const { result } = renderHook(() => useWorkflowRunValidation(), { wrapper })
    expect(result.current.hasValidationErrors).toBe(false)
    expect(result.current.warningNodes).toEqual([])
    expect(result.current.validateBeforeRun()).toBe(true)
    expect(screen.queryByText('workflow.panel.checklistTip')).not.toBeInTheDocument()
  })
})

describe('HITL release gate in workflow validation', () => {
  it.each([
    { version: '1', enabled: false, allowed: true, expectedWarningNodes: [] },
    {
      version: '2',
      enabled: false,
      allowed: false,
      expectedWarningNodes: [
        expect.objectContaining({
          id: 'review',
          errorMessages: ['workflow.nodes.humanInputV2.disabled'],
        }),
      ],
    },
    { version: '2', enabled: true, allowed: true, expectedWarningNodes: [] },
  ])(
    'validates V$version with enabled=$enabled before running and publishing',
    async ({ version, enabled, allowed, expectedWarningNodes }) => {
      mockHitlIm.enabled = enabled
      const start = createInputNode()
      const humanInput = createNode({
        id: 'review',
        data: {
          type: BlockEnum.HumanInput,
          title: 'Review',
          version,
          form_content: 'Please approve',
          inputs: [],
          user_actions: [{ id: 'approve', title: 'Approve', button_style: 'primary' }],
          timeout: 36,
          timeout_unit: 'hour',
          ...(version === '1'
            ? { delivery_methods: [{ id: 'webapp', type: 'webapp', enabled: true }] }
            : {
                recipients_spec: [{ type: 'initiator' }],
                message_template: { subject: 'Review request', body: 'Please review {{#url#}}' },
                debug_mode: { enabled: false, channels: [] },
              }),
        },
      })
      const { wrapper } = createChecklistWrapper({
        nodes: [start, humanInput],
        edges: [createEdge({ source: 'start', target: 'review' })],
      })
      const { result } = renderHook(
        () => ({
          run: useWorkflowRunValidation(),
          publish: useChecklistBeforePublish(),
        }),
        { wrapper },
      )

      expect(result.current.run.hasValidationErrors).toBe(!allowed)
      expect(result.current.run.warningNodes).toEqual(expectedWarningNodes)
      act(() => {
        expect(result.current.run.validateBeforeRun()).toBe(allowed)
      })
      await act(async () => {
        expect(await result.current.publish.handleCheckBeforePublish()).toBe(allowed)
      })
    },
  )
})

describe('HITL contact recipient availability', () => {
  const existingContact = {
    id: 'existing',
    name: 'Existing contact',
    email: 'existing@example.com',
    type: 'external' as const,
    im_providers: [],
  }

  function graphWithRecipients(recipients: HumanInputV2Recipient[], version: '1' | '2' = '2') {
    return {
      nodes: [
        createInputNode(),
        createNode({
          id: 'review',
          data: {
            type: BlockEnum.HumanInput,
            title: 'Review',
            version,
            form_content: 'Please approve',
            inputs: [],
            user_actions: [{ id: 'approve', title: 'Approve', button_style: 'primary' }],
            timeout: 36,
            timeout_unit: 'hour',
            ...(version === '1'
              ? { delivery_methods: [{ id: 'webapp', type: 'webapp', enabled: true }] }
              : {
                  recipients_spec: recipients,
                  message_template: { subject: 'Review request', body: 'Please review {{#url#}}' },
                  debug_mode: { enabled: false, channels: [] },
                }),
          },
        }),
      ],
      edges: [createEdge({ source: 'start', target: 'review' })],
    }
  }

  function renderRecipientValidation(
    recipients: HumanInputV2Recipient[],
    version: '1' | '2' = '2',
  ) {
    const queryClient = createChecklistQueryClient()
    const { wrapper } = createChecklistWrapper(graphWithRecipients(recipients, version), {
      queryClient,
    })
    return {
      ...renderHook(
        () => ({ run: useWorkflowRunValidation(), publish: useChecklistBeforePublish() }),
        { wrapper },
      ),
      queryClient,
    }
  }

  it.each([
    {
      label: 'the only recipient',
      recipients: [{ type: 'contact' as const, contact_id: 'deleted' }],
    },
    {
      label: 'one of several recipients',
      recipients: [
        { type: 'contact' as const, contact_id: 'deleted' },
        { type: 'contact' as const, contact_id: 'existing' },
      ],
    },
  ])(
    'shows a checklist warning and blocks publication when $label was deleted',
    async ({ recipients }) => {
      resolveContacts.mockResolvedValue({ data: [existingContact] })
      const { result } = renderRecipientValidation(recipients)

      await waitFor(() =>
        expect(result.current.run.warningNodes).toEqual([
          expect.objectContaining({ id: 'review', errorMessages: [expect.any(String)] }),
        ]),
      )
      await act(async () => {
        expect(await result.current.publish.handleCheckBeforePublish()).toBe(false)
      })
    },
  )

  it('revalidates cached contacts before publishing and exposes deletion in the checklist', async () => {
    resolveContacts.mockResolvedValue({ data: [existingContact] })
    const { result } = renderRecipientValidation([{ type: 'contact', contact_id: 'existing' }])
    await waitFor(() => expect(resolveContacts).toHaveBeenCalled())
    await waitFor(() => expect(result.current.run.warningNodes).toEqual([]))

    resolveContacts.mockResolvedValue({ data: [] })
    await act(async () => {
      expect(await result.current.publish.handleCheckBeforePublish()).toBe(false)
    })
    await waitFor(() =>
      expect(result.current.run.warningNodes).toEqual([
        expect.objectContaining({ id: 'review', errorMessages: [expect.any(String)] }),
      ]),
    )
  })

  it('updates the checklist after contact deletion invalidates the active contact query', async () => {
    resolveContacts.mockResolvedValue({ data: [existingContact] })
    const { result, queryClient } = renderRecipientValidation([
      { type: 'contact', contact_id: 'existing' },
    ])
    await waitFor(() => expect(resolveContacts).toHaveBeenCalled())
    await waitFor(() => expect(result.current.run.hasValidationErrors).toBe(false))

    resolveContacts.mockResolvedValue({ data: [] })
    await act(async () => {
      await queryClient.invalidateQueries({
        queryKey: consoleQuery.workspaces.current.humanInput.v2.contactOptions.batch.get.key(),
      })
    })
    await waitFor(() =>
      expect(result.current.run.warningNodes).toEqual([
        expect.objectContaining({ id: 'review', errorMessages: [expect.any(String)] }),
      ]),
    )
    expect(result.current.run.validateBeforeRun()).toBe(false)
  })

  it('keeps V2 disabled without contact requests when the release gate is off', async () => {
    mockHitlIm.enabled = false
    const { result } = renderRecipientValidation([{ type: 'contact', contact_id: 'existing' }])

    expect(result.current.run.warningNodes).toEqual([
      expect.objectContaining({
        id: 'review',
        errorMessages: ['workflow.nodes.humanInputV2.disabled'],
      }),
    ])
    await act(async () => {
      expect(await result.current.publish.handleCheckBeforePublish()).toBe(false)
    })
    expect(resolveContacts).not.toHaveBeenCalled()
  })

  it('does not report contact recipients as invalid while the lookup is pending', async () => {
    let resolveLookup: (value: { data: (typeof existingContact)[] }) => void = () => {}
    resolveContacts.mockReturnValue(
      new Promise((resolve) => {
        resolveLookup = resolve
      }),
    )
    const { result } = renderRecipientValidation([{ type: 'contact', contact_id: 'existing' }])

    await waitFor(() => expect(resolveContacts).toHaveBeenCalled())
    expect(result.current.run.warningNodes).toEqual([])

    await act(async () => {
      resolveLookup({ data: [existingContact] })
    })
    await waitFor(() => expect(result.current.run.hasValidationErrors).toBe(false))
  })

  it('reports a failed recipient lookup as unverified, blocks publication, and allows a successful retry', async () => {
    resolveContacts.mockRejectedValue(new Error('Contact lookup unavailable'))
    const { result } = renderRecipientValidation([{ type: 'contact', contact_id: 'existing' }])

    await act(async () => {
      expect(await result.current.publish.handleCheckBeforePublish()).toBe(false)
    })
    await waitFor(() =>
      expect(result.current.run.warningNodes).toEqual([
        expect.objectContaining({
          id: 'review',
          errorMessages: ['workflow.nodes.humanInputV2.error.recipientVerificationFailed'],
        }),
      ]),
    )

    resolveContacts.mockResolvedValue({ data: [existingContact] })
    await act(async () => {
      expect(await result.current.publish.handleCheckBeforePublish()).toBe(true)
    })
    await waitFor(() => expect(result.current.run.warningNodes).toEqual([]))
  })

  it('does not let cached success bypass a failed fresh lookup', async () => {
    resolveContacts.mockResolvedValue({ data: [existingContact] })
    const { result } = renderRecipientValidation([{ type: 'contact', contact_id: 'existing' }])
    await waitFor(() => expect(resolveContacts).toHaveBeenCalled())
    await waitFor(() => expect(result.current.run.hasValidationErrors).toBe(false))

    resolveContacts.mockRejectedValue(new Error('Contact lookup unavailable'))
    await act(async () => {
      expect(await result.current.publish.handleCheckBeforePublish()).toBe(false)
    })
  })

  it.each([
    {
      label: 'V1 delivery settings',
      version: '1' as const,
      recipients: [],
    },
    {
      label: 'V2 non-contact recipients',
      version: '2' as const,
      recipients: [
        { type: 'initiator' as const },
        { type: 'all_workspace_contacts' as const },
        { type: 'onetime_email' as const, email: 'review@example.com' },
      ],
    },
  ])('keeps $label valid without contact requests', async ({ version, recipients }) => {
    const { result } = renderRecipientValidation(recipients, version)

    expect(result.current.run.warningNodes).toEqual([])
    await act(async () => {
      expect(await result.current.publish.handleCheckBeforePublish()).toBe(true)
    })
    expect(resolveContacts).not.toHaveBeenCalled()
  })

  it('does not report a false missing-model warning or block publish while model providers are still loading', async () => {
    let finishProviders!: (value: { data: { provider: string }[]; plugins: unknown[] }) => void
    resolveModelProvidersSummary.mockReturnValue(
      new Promise((resolve) => {
        finishProviders = resolve
      }),
    )

    const queryClient = createChecklistQueryClient()
    queryClient.removeQueries({
      queryKey: consoleQuery.workspaces.current.modelProviders.summary.get.queryKey(),
    })

    const startNode = createInputNode()
    const llmNode = createNode({
      id: 'llm',
      data: {
        ...llmDefault.defaultValue,
        type: BlockEnum.LLM,
        title: 'LLM',
        model: {
          provider: 'langgenius/openai/openai',
          name: 'gpt-4o-mini',
          mode: 'chat',
          completion_params: {},
        },
        prompt_template: [{ role: PromptRole.user, text: 'hello' }],
      },
    })
    const edges = [createEdge({ source: 'start', target: 'llm' })]

    const { wrapper } = createChecklistWrapper(
      { nodes: [startNode, llmNode], edges },
      { queryClient },
    )
    const { result } = renderHook(
      () => {
        const graphNodes = useNodes<CommonNodeType>()
        const connections = useWorkflowConnections()
        return {
          checklist: useChecklist(graphNodes, connections).needWarningNodes,
          run: useWorkflowRunValidation(),
          publish: useChecklistBeforePublish(),
        }
      },
      { wrapper },
    )

    expect(result.current.checklist).toEqual([])
    expect(result.current.run.hasValidationErrors).toBe(false)
    expect(result.current.run.isValidationPending).toBe(true)
    expect(result.current.run.validateBeforeRun()).toBe(false)

    let publishResult: boolean | undefined
    const publishPromise = act(async () => {
      publishResult = await result.current.publish.handleCheckBeforePublish()
    })

    await waitFor(() => expect(resolveModelProvidersSummary).toHaveBeenCalled())
    finishProviders({
      data: [{ provider: 'langgenius/openai/openai' }],
      plugins: [],
    })
    await publishPromise
    expect(publishResult).toBe(true)
    await waitFor(() => expect(result.current.run.isValidationPending).toBe(false))
  })

  it('distinguishes failed validation catalogs from loading, exposes retryValidation, and keeps cached validation usable during background refreshes', async () => {
    let resolveRetry!: (value: { data: { provider: string }[]; plugins: unknown[] }) => void
    let rejectBackgroundRefresh!: (reason?: unknown) => void
    resolveModelProvidersSummary
      .mockRejectedValueOnce(new Error('Provider service unavailable'))
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveRetry = resolve
          }),
      )
      .mockImplementationOnce(
        () =>
          new Promise((_, reject) => {
            rejectBackgroundRefresh = reject
          }),
      )

    const queryClient = createChecklistQueryClient()
    queryClient.removeQueries({
      queryKey: consoleQuery.workspaces.current.modelProviders.summary.get.queryKey(),
    })

    const startNode = createInputNode()
    const llmNode = createNode({
      id: 'llm',
      data: {
        ...llmDefault.defaultValue,
        type: BlockEnum.LLM,
        title: 'LLM',
        model: {
          provider: 'langgenius/openai/openai',
          name: 'gpt-4o-mini',
          mode: 'chat',
          completion_params: {},
        },
        prompt_template: [{ role: PromptRole.user, text: 'hello' }],
      },
    })
    const edges = [createEdge({ source: 'start', target: 'llm' })]

    const { wrapper } = createChecklistWrapper(
      { nodes: [startNode, llmNode], edges },
      { queryClient },
    )
    const { result } = renderHook(() => useWorkflowRunValidation(), { wrapper })

    await waitFor(() => expect(result.current.hasValidationLoadError).toBe(true))
    expect(result.current.hasValidationErrors).toBe(false)
    expect(result.current.isValidationPending).toBe(false)
    expect(result.current.validateBeforeRun()).toBe(false)

    act(() => {
      result.current.retryValidation()
    })
    await waitFor(() => expect(resolveModelProvidersSummary).toHaveBeenCalledTimes(2))
    expect(result.current.isValidationPending).toBe(true)
    expect(result.current.hasValidationLoadError).toBe(false)
    expect(result.current.validateBeforeRun()).toBe(false)

    await act(async () => {
      resolveRetry({
        data: [{ provider: 'langgenius/openai/openai' }],
        plugins: [],
      })
    })
    await waitFor(() => expect(result.current.isValidationPending).toBe(false))
    expect(result.current.hasValidationLoadError).toBe(false)
    expect(result.current.validateBeforeRun()).toBe(true)

    // Background refresh (even if it fails) keeps cached catalog usable instead of blocking Test Run.
    act(() => {
      void queryClient.invalidateQueries({
        queryKey: consoleQuery.workspaces.current.modelProviders.summary.get.queryKey(),
      })
    })
    await waitFor(() => expect(resolveModelProvidersSummary).toHaveBeenCalledTimes(3))
    expect(result.current.isValidationPending).toBe(false)
    expect(result.current.hasValidationLoadError).toBe(false)
    expect(result.current.validateBeforeRun()).toBe(true)

    await act(async () => {
      rejectBackgroundRefresh(new Error('Transient refresh failure'))
    })
    expect(result.current.isValidationPending).toBe(false)
    expect(result.current.hasValidationLoadError).toBe(false)
    expect(result.current.validateBeforeRun()).toBe(true)
  })

  it('aborts publish with a request error instead of a missing-model error when model providers fail to load', async () => {
    resolveModelProvidersSummary.mockRejectedValue(new Error('Provider service unavailable'))

    const queryClient = createChecklistQueryClient()
    queryClient.removeQueries({
      queryKey: consoleQuery.workspaces.current.modelProviders.summary.get.queryKey(),
    })

    const startNode = createInputNode()
    const llmNode = createNode({
      id: 'llm',
      data: {
        ...llmDefault.defaultValue,
        type: BlockEnum.LLM,
        title: 'LLM',
        model: {
          provider: 'langgenius/openai/openai',
          name: 'gpt-4o-mini',
          mode: 'chat',
          completion_params: {},
        },
        prompt_template: [{ role: PromptRole.user, text: 'hello' }],
      },
    })
    const edges = [createEdge({ source: 'start', target: 'llm' })]

    const { wrapper } = createChecklistWrapper(
      { nodes: [startNode, llmNode], edges },
      { queryClient },
    )
    const { result } = renderHook(() => useChecklistBeforePublish(), { wrapper })

    const toastErrorSpy = vi.spyOn(toast, 'error')
    let publishResult: boolean | undefined
    await act(async () => {
      publishResult = await result.current.handleCheckBeforePublish()
    })

    expect(publishResult).toBe(false)
    expect(toastErrorSpy).not.toHaveBeenCalledWith(
      expect.stringContaining('workflow.errorMsg.configureModel'),
    )
    toastErrorSpy.mockRestore()
  })
})
