import type { BlockDefaultValue } from '../../block-selector/types'
import type { TestEditorResource } from '../../editor-resource/__tests__/fixture-resource'
import type { AvailableNodesMetaData } from '../../hooks-store/store'
import type { Edge, Node } from '../../types'
import type { consoleClient } from '@/service/console'
import { zWorkflowAgentComposerResponse } from '@dify/contracts/api/console/apps/zod.gen'
import { act, waitFor } from '@testing-library/react'
import { use, useLayoutEffect } from 'react'
import { useEdges, useNodes } from 'reactflow'
import { onTestFinished } from 'vite-plus/test'
import { createExternalAgentWorkflowPreviewData } from '@/features/agent-v2/external-agent/workflow-preview/defaults'
import { isExternalAgentWorkflowPreviewData } from '@/features/agent-v2/external-agent/workflow-preview/types'
import { createExternalAgentAsset } from '@/test/console/external-agents'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper, seedAppDslVersion } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { createEdge, createNode } from '../../__tests__/fixtures'
import { renderWorkflowFlowHook } from '../../__tests__/workflow-test-env'
import { WORKFLOW_COMMON_NODES } from '../../constants/node'
import { HooksStoreContext } from '../../hooks-store/store'
import { useWorkflowNodeCatalog } from '../../node-catalog'
import AgentV2Default from '../../nodes/agent-v2/default'
import endDefault from '../../nodes/end/default'
import { createDefaultFormInputByType } from '../../nodes/human-input/types'
import { CUSTOM_ITERATION_START_NODE } from '../../nodes/iteration-start/constants'
import { BlockEnum, InputVarType } from '../../types'
import { writeWorkflowClipboard } from '../../utils/clipboard'
import { useNodesInteractions } from '../use-nodes-interactions'

const createAgent = vi.hoisted(() =>
  vi.fn<typeof consoleClient.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.put>(),
)
const releaseGate = vi.hoisted(() => ({ enabled: true }))
vi.mock('@/config', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/config')>()),
  get ENABLE_HITL_IM() {
    return releaseGate.enabled
  },
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.put': (input) =>
        createAgent(input),
    }),
  }
})

const workflowNode = (
  type: BlockEnum,
  id: string,
  overrides: Parameters<typeof createNode>[0] = {},
) => {
  const definition = [...WORKFLOW_COMMON_NODES, endDefault].find(
    (node) => node.metaData.type === type,
  )!
  return createNode({
    id,
    ...overrides,
    data: { ...definition.defaultValue, type, title: id, ...overrides.data },
  })
}
const codeNode = (id: string, overrides: Parameters<typeof createNode>[0] = {}) =>
  workflowNode(BlockEnum.Code, id, overrides)

// These commands are shared by the canvas, node menus, and keyboard handlers.
// Keep the graph, node catalog, clipboard codec, and history implementations real.
function useEditingCommands() {
  const catalog = useWorkflowNodeCatalog()
  const hooksStore = use(HooksStoreContext)!
  useLayoutEffect(() => {
    const nodesMap = catalog.nodesMap as NonNullable<AvailableNodesMetaData['nodesMap']>
    hooksStore.setState({
      availableNodesMetaData: {
        nodes: catalog.nodes.map((node) => nodesMap[node.metaData.type]),
        nodesMap,
      },
    })
  }, [catalog, hooksStore])
  return {
    ...useNodesInteractions(),
    nodes: useNodes<Node['data']>(),
    edges: useEdges<Edge['data']>(),
  }
}
function setup({
  nodes = [codeNode('a'), codeNode('b'), codeNode('c')],
  edges = [],
  chatflow = false,
  resource = { kind: 'app', appId: 'app-1', mode: chatflow ? 'advanced-chat' : 'workflow' },
  readonly = false,
}: {
  nodes?: Node[]
  edges?: Edge[]
  chatflow?: boolean
  resource?: TestEditorResource
  readonly?: boolean
} = {}) {
  const { queryClient } = createConsoleQueryWrapper()
  seedModelProviderQueries(queryClient)
  seedAppDslVersion(queryClient, '1.0.0')
  const sync = vi.fn(async () => null)
  const rendered = renderWorkflowFlowHook(useEditingCommands, {
    nodes,
    edges,
    queryClient,
    resource,
    historyStore: { nodes, edges },
    initialStoreState: { canvasReadOnly: readonly },
    hooksStoreProps: { doSyncWorkflowDraft: sync },
  })
  return { ...rendered, sync }
}
async function paste(
  clipboardNodes: Node[],
  clipboardEdges: Edge[] = [],
  options: Parameters<typeof setup>[0] = {},
) {
  const test = setup(options)
  await writeWorkflowClipboard({ nodes: clipboardNodes, edges: clipboardEdges }, '1.0.0')
  await act(async () => test.result.current.handleNodesPaste())
  return test
}
beforeEach(async () => {
  releaseGate.enabled = true
  createAgent.mockReset()
  await navigator.clipboard.writeText('')
})

it.each(['add', 'replace'] as const)(
  'restores legacy approval %s without migration when the release gate is off',
  (command) => {
    releaseGate.enabled = false
    const legacy = workflowNode(BlockEnum.HumanInput, 'legacy')
    const { result } = setup({ nodes: [legacy, codeNode('target')] })

    act(() => {
      if (command === 'add')
        result.current.handleNodeAdd({ nodeType: BlockEnum.HumanInput }, { prevNodeId: 'legacy' })
      else result.current.handleNodeChange('target', BlockEnum.HumanInput, 'source')
    })

    const approvals = result.current.nodes.filter((node) => node.data.type === BlockEnum.HumanInput)
    expect(approvals).toHaveLength(2)
    expect(approvals.every((node) => !('version' in node.data))).toBe(true)
    expect(
      approvals.every(
        (node) => 'delivery_methods' in node.data && Array.isArray(node.data.delivery_methods),
      ),
    ).toBe(true)
  },
)

function expectRestoredLegacyApprovals(nodes: Node[]) {
  expect(nodes).toHaveLength(2)
  expect(nodes.every((node) => !('version' in node.data))).toBe(true)
}

it('restores ordinary legacy approval paste when the release gate is off', async () => {
  releaseGate.enabled = false
  const legacy = workflowNode(BlockEnum.HumanInput, 'legacy')
  const { result } = await paste([legacy], [], { nodes: [legacy] })

  expectRestoredLegacyApprovals(result.current.nodes)
})

it('restores ordinary legacy approval duplicate when the release gate is off', async () => {
  releaseGate.enabled = false
  const legacy = workflowNode(BlockEnum.HumanInput, 'legacy')
  const { result } = setup({ nodes: [legacy] })
  await act(async () => result.current.handleNodesDuplicate('legacy'))

  await waitFor(() => expect(result.current.nodes).toHaveLength(2))
  expectRestoredLegacyApprovals(result.current.nodes)
})

it.each(['add', 'replace'] as const)(
  'rejects %s overrides that smuggle V2 data through the legacy catalog when the release gate is off',
  (command) => {
    releaseGate.enabled = false
    const { result, sync } = setup({ nodes: [codeNode('target')] })
    const before = result.current.nodes
    const override = {
      ...AgentV2Default.defaultValue,
      agent_binding: { binding_type: 'inline_agent' },
      agent_node_kind: 'dify_agent',
      version: '2',
    } satisfies BlockDefaultValue

    act(() => {
      if (command === 'add')
        result.current.handleNodeAdd(
          { nodeType: BlockEnum.HumanInput, pluginDefaultValue: override },
          {},
        )
      else result.current.handleNodeChange('target', BlockEnum.HumanInput, 'source', override)
    })

    expect(result.current.nodes).toEqual(before)
    expect(sync).not.toHaveBeenCalled()
  },
)

it('rejects pasted V2 approvals without changing existing wire data when the release gate is off', async () => {
  releaseGate.enabled = false
  const v2 = workflowNode(BlockEnum.HumanInputV2, 'v2', {
    data: { type: BlockEnum.HumanInput, version: '2', recipients_spec: [{ type: 'initiator' }] },
  })
  const before = structuredClone(v2)
  const { result, sync } = await paste([v2], [], { nodes: [codeNode('target')] })

  expect(result.current.nodes.map((node) => node.id)).toEqual(['target'])
  expect(v2).toEqual(before)
  expect(sync).not.toHaveBeenCalled()
})

it('selects a different node for inspection and clears the inspector selection', () => {
  const { result } = setup({
    nodes: [codeNode('a', { selected: true, data: { selected: true } }), codeNode('b')],
  })
  act(() => result.current.handleNodeSelect('b'))
  expect(result.current.nodes.map((node) => [node.id, node.selected, node.data.selected])).toEqual([
    ['a', false, false],
    ['b', true, true],
  ])
  act(() => result.current.handleNodesCancelSelected())
  expect(result.current.nodes.every((node) => !node.data.selected)).toBe(true)
})

it('connects nodes once, records the connection in history, and rejects cross-container links', () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
  const { result, store } = setup({
    nodes: [
      codeNode('a'),
      codeNode('b'),
      workflowNode(BlockEnum.Iteration, 'container'),
      codeNode('child', {
        parentId: 'container',
        data: { isInIteration: true, iteration_id: 'container' },
      }),
    ],
  })
  const connection = { source: 'a', sourceHandle: 'source', target: 'b', targetHandle: 'target' }
  act(() => {
    result.current.handleNodeConnect(connection)
    result.current.handleNodeConnect(connection)
    result.current.handleNodeConnect({ ...connection, target: 'child' })
  })
  expect(result.current.edges).toEqual([expect.objectContaining(connection)])
  expect(
    result.current.nodes.find((node) => node.id === 'a')?.data._connectedSourceHandleIds,
  ).toEqual(['source'])
  expect(
    result.current.nodes.find((node) => node.id === 'b')?.data._connectedTargetHandleIds,
  ).toEqual(['target'])
  act(() => {
    vi.advanceTimersByTime(500)
  })
  expect(store.temporal.getState().pastStates).toHaveLength(1)
  act(() => result.current.handleHistoryBack())
  expect(result.current.edges).toEqual([])
  act(() => result.current.handleHistoryForward())
  expect(result.current.edges).toEqual([expect.objectContaining(connection)])
})

it.each(['delete', 'disconnect'] as const)(
  '%s removes only the affected connections and can be undone and redone',
  (action) => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] })
    onTestFinished(() => {
      vi.useRealTimers()
    })
    const nodes = [codeNode('a', { data: { selected: true } }), codeNode('b'), codeNode('c')]
    const edges = [
      createEdge({ id: 'a-b', source: 'a', target: 'b' }),
      createEdge({ id: 'b-c', source: 'b', target: 'c' }),
    ]
    const { result, store, sync } = setup({ nodes, edges })
    act(() => {
      if (action === 'delete') result.current.handleNodesDelete()
      else result.current.handleNodeDisconnect('a')
    })
    expect(result.current.edges.map((edge) => edge.id)).toEqual(['b-c'])
    expect(result.current.nodes.map((node) => node.id)).toEqual(
      action === 'delete' ? ['b', 'c'] : ['a', 'b', 'c'],
    )
    act(() => store.getState().flushPendingSync())
    expect(sync).toHaveBeenCalledTimes(1)
    act(() => {
      vi.advanceTimersByTime(500)
    })
    expect(store.temporal.getState().pastStates).toHaveLength(1)
    act(() => {
      store.setState({ canvasReadOnly: true })
      result.current.handleHistoryBack()
    })
    expect(result.current.edges.map((edge) => edge.id)).toEqual(['b-c'])
    act(() => {
      store.setState({ canvasReadOnly: false })
      result.current.handleHistoryBack()
    })
    expect(result.current.nodes.map((node) => node.id)).toEqual(['a', 'b', 'c'])
    expect(result.current.edges.map((edge) => edge.id)).toEqual(['a-b', 'b-c'])
    act(() => {
      store.setState({ canvasReadOnly: true })
      result.current.handleHistoryForward()
    })
    expect(result.current.edges.map((edge) => edge.id)).toEqual(['a-b', 'b-c'])
    act(() => {
      store.setState({ canvasReadOnly: false })
      result.current.handleHistoryForward()
    })
    expect(result.current.edges.map((edge) => edge.id)).toEqual(['b-c'])
  },
)

it('preserves graph and clipboard when editing commands run on a readonly canvas', async () => {
  const nodes = [codeNode('a', { data: { selected: true } }), codeNode('b')]
  const edges = [createEdge({ source: 'a', target: 'b' })]
  const { result, store, sync } = setup({ nodes, edges, readonly: true })
  const initialNodes = result.current.nodes
  const initialEdges = result.current.edges
  await act(async () => {
    result.current.handleNodesCopy()
    await result.current.handleNodesPaste()
    result.current.handleNodesDelete()
    result.current.handleNodeDisconnect('a')
    store.getState().flushPendingSync()
  })
  expect(result.current.nodes).toEqual(initialNodes)
  expect(result.current.edges).toEqual(initialEdges)
  expect(await navigator.clipboard.readText()).toBe('')
  expect(sync).not.toHaveBeenCalled()
})

it('saves resize dimensions in undo history', () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
  const { result, store } = setup({
    nodes: [
      workflowNode(BlockEnum.Iteration, 'a', {
        data: { type: BlockEnum.Iteration, _children: [] },
        position: { x: 10, y: 20 },
        width: 100,
        height: 80,
      }),
    ],
  })
  act(() =>
    result.current.handleNodeResize('a', {
      x: 30,
      y: 40,
      width: 260,
      height: 140,
      direction: [1, 1],
    }),
  )
  expect(result.current.nodes[0]).toMatchObject({
    position: { x: 30, y: 40 },
    width: 260,
    height: 140,
    data: { width: 260, height: 140 },
  })
  act(() => {
    vi.advanceTimersByTime(500)
  })
  expect(store.temporal.getState().pastStates).toHaveLength(1)
  act(() => result.current.handleHistoryBack())
  expect(result.current.nodes[0]).toMatchObject({
    position: { x: 10, y: 20 },
    width: 100,
    height: 80,
  })
  act(() => result.current.handleHistoryForward())
  expect(result.current.nodes[0]).toMatchObject({ width: 260, height: 140 })
  act(() => {
    store.setState({ canvasReadOnly: true })
    result.current.handleNodeResize('a', { x: 0, y: 0, width: 500, height: 500, direction: [1, 1] })
  })
  expect(result.current.nodes[0]).toMatchObject({
    position: { x: 30, y: 40 },
    width: 260,
    height: 140,
  })
})

it('copies selected nodes with their internal connections and pastes an independent graph', async () => {
  const nodes = [
    codeNode('a', { data: { _isBundled: true } }),
    codeNode('b', { data: { _isBundled: true } }),
    codeNode('c'),
  ]
  const edges = [
    createEdge({ id: 'a-b', source: 'a', target: 'b' }),
    createEdge({ id: 'b-c', source: 'b', target: 'c' }),
  ]
  const { result } = setup({ nodes, edges })
  act(() => result.current.handleNodesCopy())
  const copied = JSON.parse(await navigator.clipboard.readText())
  expect(copied.nodes.map((node: Node) => node.id)).toEqual(['a', 'b'])
  expect(copied.edges.map((edge: Edge) => edge.id)).toEqual(['a-b'])
  await act(async () => result.current.handleNodesPaste())
  const added = result.current.nodes.filter(
    (node) => !nodes.some((original) => original.id === node.id),
  )
  expect(added.map((node) => node.data.title)).toEqual(['a (1)', 'b (1)'])
  expect(result.current.edges).toContainEqual(
    expect.objectContaining({ source: added[0]!.id, target: added[1]!.id }),
  )
  expect(result.current.edges).toHaveLength(3)
})

// spec: credential-management/paste-tools-into-a-knowledge-pipeline-or-snippet
it.each([
  { kind: 'knowledge-pipeline', pipelineId: 'pipeline-1' },
  { kind: 'snippet', snippetId: 'snippet-1' },
  { kind: 'app', appId: 'app-1', mode: 'workflow' },
] as const)(
  'pastes tool authorization and internal reuse references into the $kind editor',
  async (resource) => {
    const appUser = {
      credential_source: 'end_user',
      end_user_auth: { allowed_credential_types: ['api-key'], purpose: 'Search' },
      test_credential_id: 'test-only',
    }
    const tools = [
      workflowNode(BlockEnum.Tool, 'source', { data: appUser }),
      workflowNode(BlockEnum.Tool, 'reuse', {
        data: { credential_source: 'reuse_node', reuse_node_id: 'source' },
      }),
      workflowNode(BlockEnum.Tool, 'workspace', {
        data: { credential_source: 'workspace', credential_id: 'shared-key' },
      }),
    ]
    const { result } = await paste(tools, [], { nodes: [], resource })
    const [source, reuse, workspace] = result.current.nodes
    expect(source!.id).not.toBe('source')
    const expectedAuthorization =
      resource.kind === 'app'
        ? appUser
        : {
            credential_source: 'workspace',
            credential_id: undefined,
            end_user_auth: undefined,
            test_credential_id: undefined,
          }
    expect(source!.data).toMatchObject(expectedAuthorization)
    expect(reuse!.data).toMatchObject({
      credential_source: 'reuse_node',
      reuse_node_id: source!.id,
    })
    expect(workspace!.data).toMatchObject({
      credential_source: 'workspace',
      credential_id: 'shared-key',
    })
    const clipboard = JSON.parse(await navigator.clipboard.readText())
    expect(clipboard.nodes[0].data).toMatchObject(appUser)
  },
)

it('keeps the selected agent while requesting a fresh binding for a pasted external node', async () => {
  const asset = createExternalAgentAsset()
  const source = createNode({
    id: 'source',
    data: {
      type: BlockEnum.AgentV2,
      ...createExternalAgentWorkflowPreviewData(asset),
      agent_binding: {
        binding_type: 'roster_agent',
        agent_id: asset.id,
        binding_epoch: 'source-epoch',
      },
    },
  })
  const { result } = await paste([source], [], { nodes: [source] })
  const original = result.current.nodes.find((node) => node.id === source.id)
  const pasted = result.current.nodes.find((node) => node.id !== source.id)
  expect(original?.data).toMatchObject({ agent_binding: { binding_epoch: 'source-epoch' } })
  expect(pasted?.data).toMatchObject({
    agent_binding: { agent_id: asset.id, binding_epoch: undefined },
  })
})

it.each([
  { titles: ['Existing'], expected: 'Clipboard' },
  { titles: ['Clipboard', 'Clipboard (1)'], expected: 'Clipboard (2)' },
])('resolves pasted names against existing titles $titles', async ({ titles, expected }) => {
  const { result } = await paste([codeNode('clipboard', { data: { title: 'Clipboard' } })], [], {
    nodes: titles.map((title, index) => codeNode(`existing-${index}`, { data: { title } })),
  })
  expect(result.current.nodes.find((node) => !node.id.startsWith('existing-'))?.data.title).toBe(
    expected,
  )
})

const memory = {
  window: { enabled: false, size: 50 },
  query_prompt_template: '{{#sys.query#}}\n\n{{#sys.files#}}',
}
const promptTemplate = [{ role: 'user', text: '{{#start.query#}}' }]
it.each(
  [
    BlockEnum.LLM,
    BlockEnum.QuestionClassifier,
    BlockEnum.ParameterExtractor,
    BlockEnum.Agent,
  ].flatMap((type) => [
    { type, chatflow: false },
    { type, chatflow: true },
  ]),
)(
  'preserves $type memory only when pasting into chatflow=$chatflow',
  async ({ type, chatflow }) => {
    const source = workflowNode(type, 'source', {
      data: { type, memory, prompt_template: promptTemplate },
    })
    const { result } = await paste([source], [], { nodes: [], chatflow })
    const added = result.current.nodes[0]!
    expect('memory' in added.data).toBe(chatflow)
    expect(added.data).toMatchObject({
      prompt_template: promptTemplate,
      ...(chatflow ? { memory } : {}),
    })
    expect(source.data).toHaveProperty('memory', memory)
  },
)

it.each([BlockEnum.Iteration, BlockEnum.Loop])(
  'copies a selected %s and its children without nesting the pasted container into itself',
  async (type) => {
    const parent = workflowNode(type, 'parent', {
      selected: true,
      data: { type, selected: true, _children: [{ nodeId: 'child', nodeType: BlockEnum.LLM }] },
    })
    const child = workflowNode(BlockEnum.LLM, 'child', {
      parentId: 'parent',
      data: { type: BlockEnum.LLM, memory, prompt_template: promptTemplate },
    })
    const { result } = setup({ nodes: [parent, child] })
    act(() => result.current.handleNodesCopy('parent'))
    await act(async () => result.current.handleNodesPaste())
    const addedParent = result.current.nodes.find(
      (node) => node.id !== 'parent' && node.data.type === type,
    )!
    const addedChild = result.current.nodes.find(
      (node) => node.id !== 'child' && node.data.type === BlockEnum.LLM,
    )!
    expect(addedParent.parentId).toBeUndefined()
    expect(addedChild.parentId).toBe(addedParent.id)
    expect(addedChild.data).not.toHaveProperty('memory')
    expect(child.data).toHaveProperty('memory', memory)
  },
)

it.each([BlockEnum.End, BlockEnum.Iteration, BlockEnum.Loop])(
  'rejects pasting %s into an iteration',
  async (type) => {
    const parent = workflowNode(BlockEnum.Iteration, 'parent', {
      selected: true,
      data: { type: BlockEnum.Iteration, _children: [] },
    })
    const { result } = await paste([workflowNode(type, 'source')], [], {
      nodes: [parent],
    })
    expect(result.current.nodes.map((node) => node.id)).toEqual(['parent'])
  },
)
it.each([BlockEnum.Iteration, BlockEnum.Loop])(
  'pastes human input into a %s with the correct parent relationship',
  async (type) => {
    const parent = workflowNode(type, 'parent', { selected: true })
    const { result } = await paste([workflowNode(BlockEnum.HumanInput, 'source')], [], {
      nodes: [parent],
    })
    const child = result.current.nodes.find((node) => node.id !== 'parent')!
    expect(child.parentId).toBe('parent')
    expect(child.data).toMatchObject({
      isInIteration: type === BlockEnum.Iteration,
      isInLoop: type === BlockEnum.Loop,
    })
    expect(result.current.nodes[0]!.data._children).toContainEqual({
      nodeId: child.id,
      nodeType: BlockEnum.HumanInput,
    })
  },
)

it.each([InputVarType.select, InputVarType.singleFile, InputVarType.multiFiles])(
  'requires migration before duplicating a legacy approval with a supported %s field',
  async (type) => {
    const input = createDefaultFormInputByType(type, 'decision')
    const legacy = workflowNode(BlockEnum.HumanInput, 'legacy', { data: { inputs: [input] } })
    const { result } = setup({ nodes: [legacy] })

    await act(async () => result.current.handleNodesDuplicate('legacy'))

    expect(result.current.nodes).toHaveLength(1)
    expect(result.current.nodes[0]?.data).toMatchObject({ inputs: [input] })
  },
)

it('duplicates a legacy approval without changing its input when the release gate is off', async () => {
  releaseGate.enabled = false
  const input = createDefaultFormInputByType(InputVarType.select, 'decision')
  const legacy = workflowNode(BlockEnum.HumanInput, 'legacy', { data: { inputs: [input] } })
  const { result } = setup({ nodes: [legacy] })

  await act(async () => result.current.handleNodesDuplicate('legacy'))
  await waitFor(() => expect(result.current.nodes).toHaveLength(2))

  expect(result.current.nodes.find((node) => node.id !== legacy.id)?.data).toMatchObject({
    type: BlockEnum.HumanInput,
    inputs: [input],
  })
})

it.each(['add', 'replace'] as const)(
  'allows legacy %s while blocking v2 when the release gate is off',
  (command) => {
    releaseGate.enabled = false
    const legacy = workflowNode(BlockEnum.HumanInput, 'legacy', {
      data: { inputs: [createDefaultFormInputByType(InputVarType.select, 'decision')] },
    })
    const { result } = setup({ nodes: [legacy, codeNode('target')] })

    act(() => {
      if (command === 'add') {
        result.current.handleNodeAdd({ nodeType: BlockEnum.HumanInput }, { prevNodeId: 'legacy' })
      } else {
        result.current.handleNodeChange('target', BlockEnum.HumanInput, 'source')
      }
    })
    expect(
      result.current.nodes.filter((node) => node.data.type === BlockEnum.HumanInput),
    ).toHaveLength(2)
    const count = result.current.nodes.length

    act(() => result.current.handleNodeAdd({ nodeType: BlockEnum.HumanInputV2 }, {}))
    expect(result.current.nodes).toHaveLength(count)
  },
)

it.each(['insert', 'replace'] as const)(
  '%s an external agent in the workflow graph and syncs its configuration and connections',
  async (command) => {
    const externalAgentData = createExternalAgentWorkflowPreviewData(createExternalAgentAsset())
    const { result, sync } = setup({
      nodes:
        command === 'insert'
          ? [codeNode('a'), codeNode('b')]
          : [codeNode('a'), codeNode('target', { data: { selected: true } }), codeNode('b')],
      edges:
        command === 'insert'
          ? [createEdge({ source: 'a', target: 'b' })]
          : [
              createEdge({ source: 'a', target: 'target' }),
              createEdge({ source: 'target', target: 'b' }),
            ],
    })
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] })
    onTestFinished(() => {
      vi.useRealTimers()
    })

    act(() => {
      if (command === 'insert') {
        result.current.handleNodeAdd(
          { nodeType: BlockEnum.AgentV2, pluginDefaultValue: externalAgentData },
          { prevNodeId: 'a', nextNodeId: 'b' },
        )
      } else {
        result.current.handleNodeChange('target', BlockEnum.AgentV2, 'source', externalAgentData)
      }
    })
    await act(async () => vi.advanceTimersByTimeAsync(5000))
    expect(sync).toHaveBeenCalledOnce()

    const externalAgents = result.current.nodes.filter((node) =>
      isExternalAgentWorkflowPreviewData(node.data),
    )
    expect(externalAgents).toHaveLength(1)
    const externalAgent = externalAgents[0]!
    expect(externalAgent.data).toMatchObject({
      ...externalAgentData,
      type: BlockEnum.Agent,
      selected: true,
    })
    expect(externalAgent.data).not.toHaveProperty('_isTempNode')
    expect(result.current.nodes.map((node) => node.id).sort()).toEqual(
      ['a', 'b', externalAgent.id].sort(),
    )
    expect(result.current.edges).toHaveLength(2)
    expect(result.current.edges).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ source: 'a', target: externalAgent.id }),
        expect.objectContaining({ source: externalAgent.id, target: 'b' }),
      ]),
    )
    expect(createAgent).not.toHaveBeenCalled()
  },
)

it('creates an inline Agent through the service boundary and resolves the pending graph node', async () => {
  const request = createDeferred<Awaited<ReturnType<typeof createAgent>>>()
  createAgent.mockReturnValue(request.promise)
  const { result, store, sync } = setup()
  act(() => result.current.handleNodeAdd({ nodeType: BlockEnum.AgentV2 }, { prevNodeId: 'a' }))
  await waitFor(() => expect(createAgent).toHaveBeenCalledTimes(1))
  const nodeId = createAgent.mock.lastCall![0].params.node_id
  expect(result.current.nodes.find((node) => node.id === nodeId)?.data._isTempNode).toBe(true)
  expect(store.getState().openInlineAgentPanelNodeId).toBe(nodeId)
  expect(createAgent.mock.lastCall![0]).toMatchObject({
    params: { app_id: 'app-1' },
    body: {
      variant: 'workflow',
      binding: { binding_type: 'inline_agent' },
      save_strategy: 'node_job_only',
    },
  })
  await act(async () =>
    request.resolve(
      zWorkflowAgentComposerResponse.parse({
        variant: 'workflow',
        agent_soul: { schema_version: 1, prompt: { system_prompt: '' } },
        node_job: {},
        save_options: [],
        soul_lock: { locked: false },
        binding: {
          id: 'binding-1',
          node_id: nodeId,
          workflow_id: 'workflow-1',
          binding_type: 'inline_agent',
          agent_id: 'inline-agent-1',
          current_snapshot_id: 'snapshot-1',
        },
      }),
    ),
  )
  await waitFor(() =>
    expect(result.current.nodes.find((node) => node.id === nodeId)?.data).toMatchObject({
      agent_binding: {
        binding_type: 'inline_agent',
        agent_id: 'inline-agent-1',
        current_snapshot_id: 'snapshot-1',
      },
    }),
  )
  expect(result.current.nodes.find((node) => node.id === nodeId)?.data._isTempNode).toBeUndefined()
  expect(sync).toHaveBeenCalledTimes(2)
})

it('remaps a copied ordinary node dependency and edge while the HITL gate is off', async () => {
  releaseGate.enabled = false
  const source = codeNode('source-copy')
  const target = codeNode('target-copy', {
    data: {
      variables: [{ variable: 'topic', value_selector: ['source-copy', 'result'] }],
    },
  })
  const connection = createEdge({ id: 'copied-connection', source: source.id, target: target.id })
  const original = structuredClone({ source, target, connection })
  const { result } = await paste([source, target], [connection], { nodes: [] })
  const copiedSource = result.current.nodes.find((node) => node.data.title === source.data.title)!
  const copiedTarget = result.current.nodes.find((node) => node.data.title === target.data.title)!
  expect(copiedSource.id).not.toBe(source.id)
  expect(copiedTarget.id).not.toBe(target.id)
  expect(copiedTarget.data).toMatchObject({
    variables: [{ variable: 'topic', value_selector: [copiedSource.id, 'result'] }],
  })
  expect(result.current.edges).toEqual([
    expect.objectContaining({ source: copiedSource.id, target: copiedTarget.id }),
  ])
  expect({ source, target, connection }).toEqual(original)
})

it('remaps iteration children and their internal references while the HITL gate is off', async () => {
  releaseGate.enabled = false
  const parent = workflowNode(BlockEnum.Iteration, 'iteration-copy', {
    data: {
      start_node_id: 'child-start',
      _children: [
        { nodeId: 'child-source', nodeType: BlockEnum.Code },
        { nodeId: 'child-target', nodeType: BlockEnum.Code },
      ],
    },
  })
  const start = createNode({
    id: 'child-start',
    type: CUSTOM_ITERATION_START_NODE,
    parentId: parent.id,
    data: { type: BlockEnum.IterationStart, isInIteration: true, iteration_id: parent.id },
  })
  const source = codeNode('child-source', {
    parentId: parent.id,
    data: { isInIteration: true, iteration_id: parent.id },
  })
  const target = codeNode('child-target', {
    parentId: parent.id,
    data: {
      isInIteration: true,
      iteration_id: parent.id,
      variables: [{ variable: 'topic', value_selector: [source.id, 'result'] }],
    },
  })
  const { result } = await paste(
    [parent, start, source, target],
    [createEdge({ source: source.id, target: target.id })],
    { nodes: [] },
  )
  const copiedParent = result.current.nodes.find((node) => node.data.type === BlockEnum.Iteration)!
  const copiedSource = result.current.nodes.find((node) => node.data.title === source.data.title)!
  const copiedTarget = result.current.nodes.find((node) => node.data.title === target.data.title)!
  expect(copiedParent.id).not.toBe(parent.id)
  expect(copiedSource.parentId).toBe(copiedParent.id)
  expect(copiedTarget.parentId).toBe(copiedParent.id)
  const startNodeId = Reflect.get(copiedParent.data, 'start_node_id')
  expect(startNodeId).not.toBe('child-source')
  expect(result.current.nodes.find((node) => node.id === startNodeId)).toMatchObject({
    parentId: copiedParent.id,
    data: { type: BlockEnum.IterationStart },
  })
  expect(copiedTarget.data).toMatchObject({
    iteration_id: copiedParent.id,
    variables: [{ variable: 'topic', value_selector: [copiedSource.id, 'result'] }],
  })
  expect(result.current.edges[0]).toMatchObject({
    source: copiedSource.id,
    target: copiedTarget.id,
  })
})

type ContainerData = (container: string, child: string) => { container?: object; child: object }
type ContainerCase = [name: string, type: BlockEnum, childType: BlockEnum, getData: ContainerData]

it.each<ContainerCase>([
  [
    'an iteration output and a document extractor',
    BlockEnum.Iteration,
    BlockEnum.DocExtractor,
    (container, child) => ({
      container: { iterator_selector: ['outside', 'files'], output_selector: [child, 'text'] },
      child: { variable_selector: [container, 'item'] },
    }),
  ],
  [
    'a grouped variable aggregator',
    BlockEnum.Iteration,
    BlockEnum.VariableAggregator,
    (container) => {
      const variables = [
        [container, 'item'],
        ['outside', 'name'],
      ]
      return { child: { advanced_settings: { group_enabled: true, groups: [{ variables }] } } }
    },
  ],
  [
    'the image input and Jinja variables of an LLM',
    BlockEnum.Iteration,
    BlockEnum.LLM,
    (container) => ({
      child: {
        vision: { enabled: true, configs: { variable_selector: [container, 'item'] } },
        prompt_config: {
          jinja2_variables: [{ variable: 'item', value_selector: [container, 'item'] }],
        },
      },
    }),
  ],
  [
    'a file in an HTTP request body',
    BlockEnum.Iteration,
    BlockEnum.HttpRequest,
    (container) => ({
      child: { body: { type: 'binary', data: [{ type: 'file', file: [container, 'item'] }] } },
    }),
  ],
  [
    'agent parameters, including those of its tools',
    BlockEnum.Iteration,
    BlockEnum.Agent,
    (container) => {
      const value = { type: 'variable', value: [container, 'item'] }
      const tools = { type: 'constant', value: [{ parameters: { query: { auto: 0, value } } }] }
      return { child: { agent_parameters: { query: value, tools } } }
    },
  ],
  [
    'compared values in a loop and an IF/ELSE',
    BlockEnum.Loop,
    BlockEnum.IfElse,
    (container) => {
      const conditions = [
        { variable_selector: [container, 'total'], value: `{{#${container}.limit#}}` },
        { variable_selector: ['outside', 'n'], value: '{{#outside.limit#}}' },
      ]
      return { container: { break_conditions: conditions }, child: { cases: [{ conditions }] } }
    },
  ],
  [
    'a variable assigner',
    BlockEnum.Loop,
    BlockEnum.Assigner,
    (container) => ({
      child: {
        version: '2',
        items: [
          { input_type: 'variable', variable_selector: [container, 'a'], value: ['outside', 'n'] },
          { input_type: 'variable', variable_selector: ['outside', 'n'], value: [container, 'a'] },
          {
            input_type: 'constant',
            variable_selector: [container, 'b'],
            value: ['container', 'a'],
          },
        ],
      },
    }),
  ],
  [
    'a version 1 variable assigner',
    BlockEnum.Loop,
    BlockEnum.Assigner,
    (container) => ({
      child: {
        version: '1',
        assigned_variable_selector: [container, 'total'],
        input_variable_selector: ['outside', 'n'],
      },
    }),
  ],
])('points %s at the copied nodes', async (_name, type, childType, getData) => {
  const data = getData('container', 'child')
  const container = workflowNode(type, 'container', { data: data.container as Node['data'] })
  const child = workflowNode(childType, 'child', {
    parentId: container.id,
    data: data.child as Node['data'],
  })
  const { result } = setup({ nodes: [container, child] })
  await act(async () => result.current.handleNodesDuplicate(container.id))

  const { nodes } = result.current
  const copiedContainer = nodes.find((node) => node.id !== 'container' && node.data.type === type)!
  const copiedChild = nodes.find(
    (node) => node.parentId === copiedContainer.id && node.data.type === childType,
  )!
  const copiedData = getData(copiedContainer.id, copiedChild.id)
  expect(copiedContainer.data).toMatchObject(copiedData.container ?? {})
  expect(copiedChild.data).toMatchObject(copiedData.child)
  expect(nodes.find((node) => node.id === 'container')!.data).toMatchObject(data.container ?? {})
  expect(nodes.find((node) => node.id === 'child')!.data).toMatchObject(data.child)
})

it('keeps plain word lists that match the id of a copied node', async () => {
  const child = workflowNode(BlockEnum.ParameterExtractor, 'answer', {
    data: { parameters: [{ name: 'kind', options: ['answer', 'question'] }] } as Partial<
      Node['data']
    >,
  })
  const { result } = setup({ nodes: [child] })
  await act(async () => result.current.handleNodesDuplicate('answer'))
  const copy = result.current.nodes.find((node) => node.id !== 'answer')!
  expect(copy.data).toMatchObject({ parameters: [{ options: ['answer', 'question'] }] })
})
