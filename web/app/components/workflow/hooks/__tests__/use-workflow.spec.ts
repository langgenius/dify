import type { Edge, Node, NodeDefault } from '../../types'
import { act } from '@testing-library/react'
import { useStoreApi } from 'reactflow'
import { createEdge, createNode } from '../../__tests__/fixtures'
import {
  baseRunningData,
  renderWorkflowFlowHook,
  renderWorkflowHook,
} from '../../__tests__/workflow-test-env'
import { BlockClassification } from '../../block-selector/types'
import { BlockEnum, WorkflowRunningStatus } from '../../types'
import {
  useIsNodeInIteration,
  useIsNodeInLoop,
  useNodesReadOnly,
  useNodesReadOnlyByCanEdit,
  useWorkflow,
  useWorkflowGraph,
  useWorkflowReadOnly,
} from '../use-workflow'

beforeEach(() => {
  vi.clearAllMocks()
})

function createNodeDefault(type: BlockEnum): NodeDefault {
  return {
    metaData: {
      classification: BlockClassification.Default,
      sort: 0,
      type,
      title: type,
      author: 'test',
    },
    defaultValue: {},
    checkValid: () => ({ isValid: true }),
  }
}

describe('useWorkflowReadOnly', () => {
  it('should return workflowReadOnly true when status is Running', () => {
    const { result } = renderWorkflowHook(() => useWorkflowReadOnly(), {
      initialStoreState: {
        workflowRunningData: baseRunningData(),
      },
    })
    expect(result.current.workflowReadOnly).toBe(true)
  })

  it('should return workflowReadOnly false when status is Succeeded', () => {
    const { result } = renderWorkflowHook(() => useWorkflowReadOnly(), {
      initialStoreState: {
        workflowRunningData: baseRunningData({
          result: { status: WorkflowRunningStatus.Succeeded },
        }),
      },
    })
    expect(result.current.workflowReadOnly).toBe(false)
  })

  it('should return workflowReadOnly false when no running data', () => {
    const { result } = renderWorkflowHook(() => useWorkflowReadOnly())
    expect(result.current.workflowReadOnly).toBe(false)
  })

  it('should return workflowReadOnly true when canvas is read only', () => {
    const { result } = renderWorkflowHook(() => useWorkflowReadOnly(), {
      initialStoreState: {
        canvasReadOnly: true,
      },
    })

    expect(result.current.workflowReadOnly).toBe(true)
  })

  it('should expose getWorkflowReadOnly that reads from store state', () => {
    const { result, store } = renderWorkflowHook(() => useWorkflowReadOnly())

    expect(result.current.getWorkflowReadOnly()).toBe(false)

    act(() => {
      store.setState({
        workflowRunningData: baseRunningData({ task_id: 'task-2' }),
      })
    })

    expect(result.current.getWorkflowReadOnly()).toBe(true)
  })
})

describe('useNodesReadOnly', () => {
  it('should use the default HooksStoreContext from the workflow test helper', () => {
    const { result } = renderWorkflowHook(() => useNodesReadOnly())
    expect(result.current.nodesReadOnly).toBe(false)
    expect(result.current.getNodesReadOnly()).toBe(false)
  })

  it('should return true when explicit edit permission is denied before HooksStoreContext is available', () => {
    const { result } = renderWorkflowHook(() => useNodesReadOnlyByCanEdit(false))
    expect(result.current.nodesReadOnly).toBe(true)
    expect(result.current.getNodesReadOnly()).toBe(true)
    expect(result.current.getDraftReadOnly()).toBe(true)
  })

  it('should expose getNodesReadOnly that reads from store state', () => {
    const { result, store } = renderWorkflowHook(() => useNodesReadOnly(), {
      hooksStoreProps: {},
    })

    expect(result.current.getNodesReadOnly()).toBe(false)

    act(() => {
      store.setState({ isRestoring: true })
    })
    expect(result.current.getNodesReadOnly()).toBe(true)
    expect(result.current.getDraftReadOnly()).toBe(true)
    expect(result.current.nodesReadOnly).toBe(true)
    act(() => store.setState({ isRestoring: false }))
    expect(result.current.nodesReadOnly).toBe(false)
    expect(result.current.getNodesReadOnly()).toBe(false)
    expect(result.current.getDraftReadOnly()).toBe(false)
  })

  it('should return true when status is Running', () => {
    const { result } = renderWorkflowHook(() => useNodesReadOnly(), {
      hooksStoreProps: {},
      initialStoreState: {
        workflowRunningData: baseRunningData(),
      },
    })
    expect(result.current.nodesReadOnly).toBe(true)
    expect(result.current.getDraftReadOnly()).toBe(false)
  })

  it('should return true when status is Paused', () => {
    const { result } = renderWorkflowHook(() => useNodesReadOnly(), {
      hooksStoreProps: {},
      initialStoreState: {
        workflowRunningData: baseRunningData({ result: { status: WorkflowRunningStatus.Paused } }),
      },
    })
    expect(result.current.nodesReadOnly).toBe(true)
    expect(result.current.getDraftReadOnly()).toBe(false)
  })

  it('should return true when historyWorkflowData is present', () => {
    const { result } = renderWorkflowHook(() => useNodesReadOnly(), {
      hooksStoreProps: {},
      initialStoreState: {
        historyWorkflowData: { id: 'run-1', status: 'succeeded' },
      },
    })
    expect(result.current.nodesReadOnly).toBe(true)
  })

  it('should return true when canvas is read only', () => {
    const { result } = renderWorkflowHook(() => useNodesReadOnly(), {
      initialStoreState: {
        canvasReadOnly: true,
      },
    })

    expect(result.current.nodesReadOnly).toBe(true)
  })

  it('should return true when edit permission is denied by HooksStoreContext', () => {
    const { result } = renderWorkflowHook(() => useNodesReadOnly(), {
      hooksStoreProps: {
        accessControl: {
          canEdit: false,
          canRun: true,
          canImportExportDSL: true,
          canReleaseAndVersion: true,
        },
      },
    })
    expect(result.current.nodesReadOnly).toBe(true)
    expect(result.current.getNodesReadOnly()).toBe(true)
  })
})

describe('useWorkflow connection validation', () => {
  it.each([
    { source: 'start', sourceHandle: 'source', target: 'approval' },
    { source: 'approval', sourceHandle: 'approve', target: 'end' },
  ])(
    'connects $source to $target when legacy Human Input is absent from the catalog',
    (connection) => {
      const { result } = renderWorkflowFlowHook(() => useWorkflow(), {
        nodes: [
          createNode({ id: 'start', data: { type: BlockEnum.Start, title: 'Start', desc: '' } }),
          createNode({
            id: 'approval',
            data: { type: BlockEnum.HumanInput, version: '1', title: 'Approval', desc: '' },
          }),
          createNode({ id: 'end', data: { type: BlockEnum.End, title: 'End', desc: '' } }),
        ],
        edges: [],
        hooksStoreProps: {
          availableNodesMetaData: {
            nodes: [BlockEnum.Start, BlockEnum.HumanInputV2, BlockEnum.End].map(createNodeDefault),
          },
        },
      })

      expect(result.current.isValidConnection({ ...connection, targetHandle: 'target' })).toBe(true)
    },
  )

  it('should validate Agent V2 graph nodes against the Agent V2 catalog type', () => {
    const agentNode = createNode({
      id: 'agent-v2',
      data: {
        type: BlockEnum.Agent,
        title: 'Agent',
        desc: '',
        agent_node_kind: 'dify_agent',
        version: '2',
      },
    })
    const codeNode = createNode({
      id: 'code',
      data: {
        type: BlockEnum.Code,
        title: 'Code',
        desc: '',
      },
    })

    const { result } = renderWorkflowFlowHook(() => useWorkflow(), {
      nodes: [agentNode, codeNode],
      edges: [],
      hooksStoreProps: {
        availableNodesMetaData: {
          nodes: [createNodeDefault(BlockEnum.AgentV2), createNodeDefault(BlockEnum.Code)],
        },
      },
    })

    expect(
      result.current.isValidConnection({
        source: 'agent-v2',
        sourceHandle: 'source',
        target: 'code',
        targetHandle: 'target',
      }),
    ).toBe(true)
  })
})

describe.each([
  { name: 'iteration', useMembership: (id: string) => useIsNodeInIteration(id).isNodeInIteration },
  { name: 'loop', useMembership: (id: string) => useIsNodeInLoop(id).isNodeInLoop },
])('$name membership', ({ useMembership }) => {
  it('recognizes only direct children and tolerates missing nodes or parents', () => {
    const { result } = renderWorkflowFlowHook(
      () => ({
        contains: useMembership('parent'),
        missingParentContains: useMembership('missing-parent'),
      }),
      {
        nodes: [
          createNode({ id: 'parent' }),
          createNode({ id: 'child', parentId: 'parent' }),
          createNode({ id: 'grandchild', parentId: 'child' }),
          createNode({ id: 'outside' }),
        ],
        edges: [],
      },
    )
    expect(result.current.contains('child')).toBe(true)
    expect(result.current.contains('grandchild')).toBe(false)
    expect(result.current.contains('outside')).toBe(false)
    expect(result.current.contains('missing-node')).toBe(false)
    expect(result.current.missingParentContains('child')).toBe(false)
  })
})

describe('workflow performance regressions', () => {
  it('does not re-render useWorkflowReadOnly or useNodesReadOnly when streaming text chunks while Running, and updates when status finishes', () => {
    let workflowReadOnlyRenders = 0
    let nodesReadOnlyRenders = 0

    const { result: workflowReadOnlyResult, store: workflowReadOnlyStore } = renderWorkflowHook(
      () => {
        workflowReadOnlyRenders += 1
        return useWorkflowReadOnly()
      },
      { initialStoreState: { workflowRunningData: baseRunningData() } },
    )
    const { result: nodesReadOnlyResult, store: nodesReadOnlyStore } = renderWorkflowHook(
      () => {
        nodesReadOnlyRenders += 1
        return useNodesReadOnly()
      },
      { initialStoreState: { workflowRunningData: baseRunningData() } },
    )

    expect(workflowReadOnlyResult.current.workflowReadOnly).toBe(true)
    expect(nodesReadOnlyResult.current.nodesReadOnly).toBe(true)
    const initialWorkflowRenders = workflowReadOnlyRenders
    const initialNodesRenders = nodesReadOnlyRenders

    for (let i = 0; i < 20; i++) {
      const next = baseRunningData({ resultText: `streamed-token-${i}` })
      act(() => {
        workflowReadOnlyStore.getState().setWorkflowRunningData(next)
        nodesReadOnlyStore.getState().setWorkflowRunningData(next)
      })
    }

    expect(workflowReadOnlyRenders).toBe(initialWorkflowRenders)
    expect(nodesReadOnlyRenders).toBe(initialNodesRenders)

    // Positive control: transitioning out of Running must update both read-only hooks.
    const finished = baseRunningData({
      result: { status: WorkflowRunningStatus.Succeeded },
    })
    act(() => {
      workflowReadOnlyStore.getState().setWorkflowRunningData(finished)
      nodesReadOnlyStore.getState().setWorkflowRunningData(finished)
    })
    expect(workflowReadOnlyResult.current.workflowReadOnly).toBe(false)
    expect(nodesReadOnlyResult.current.nodesReadOnly).toBe(false)
  })

  it('traverses deep diamond DAGs in linear time without exponential path explosion', () => {
    const diamonds = 24
    const nodes: Node[] = [
      createNode({ id: 'root', data: { type: BlockEnum.Start, title: 'Start', desc: '' } }),
    ]
    const edges: Edge[] = []
    let prevId = 'root'
    for (let i = 0; i < diamonds; i++) {
      const leftId = `d${i}_l`
      const rightId = `d${i}_r`
      const mergeId = `d${i}_m`
      nodes.push(
        createNode({ id: leftId, data: { type: BlockEnum.Code, title: leftId, desc: '' } }),
        createNode({ id: rightId, data: { type: BlockEnum.Code, title: rightId, desc: '' } }),
        createNode({ id: mergeId, data: { type: BlockEnum.Code, title: mergeId, desc: '' } }),
      )
      edges.push(
        createEdge({ id: `e_${prevId}_${leftId}`, source: prevId, target: leftId }),
        createEdge({ id: `e_${prevId}_${rightId}`, source: prevId, target: rightId }),
        createEdge({ id: `e_${leftId}_${mergeId}`, source: leftId, target: mergeId }),
        createEdge({ id: `e_${rightId}_${mergeId}`, source: rightId, target: mergeId }),
      )
      prevId = mergeId
    }
    const sideLeaf = createNode({
      id: 'side-leaf',
      data: { type: BlockEnum.Code, title: 'Side Leaf', desc: '' },
    })
    nodes.push(sideLeaf)
    edges.push(createEdge({ id: 'e_side_leaf', source: 'd23_l', target: 'side-leaf' }))

    const startMeta = createNodeDefault(BlockEnum.Start)
    const startNodeMeta = { ...startMeta, metaData: { ...startMeta.metaData, isStart: true } }
    const codeNodeMeta = createNodeDefault(BlockEnum.Code)
    const nodesMap = Object.fromEntries(
      Object.values(BlockEnum).map((type) => [
        type,
        type === BlockEnum.Start ? startNodeMeta : createNodeDefault(type),
      ]),
    ) as Record<BlockEnum, NodeDefault>

    const { result } = renderWorkflowFlowHook(() => useWorkflow(), {
      nodes,
      edges,
      hooksStoreProps: {
        availableNodesMetaData: {
          nodes: [startNodeMeta, codeNodeMeta],
          nodesMap,
        },
      },
    })

    expect(result.current.getAfterNodesInSameBranch('root')).toHaveLength(nodes.length)
    expect(result.current.getBeforeNodesInSameBranch(prevId)).toHaveLength(nodes.length - 2)
    expect(
      result.current.isValidConnection({
        source: prevId,
        sourceHandle: 'source',
        target: 'root',
        targetHandle: 'target',
      }),
    ).toBe(false)
    expect(result.current.getTreeLeafNodes(prevId).map((node) => node.id)).toEqual([
      'side-leaf',
      'd23_l',
      'd23_r',
    ])
  })

  it('preserves nodes array order for multi-branch neighbors', () => {
    const start = createNode({
      id: 'start',
      data: { type: BlockEnum.Start, title: 'Start', desc: '' },
    })
    const branchA = createNode({
      id: 'branch-a',
      data: { type: BlockEnum.Code, title: 'A', desc: '' },
    })
    const branchB = createNode({
      id: 'branch-b',
      data: { type: BlockEnum.Code, title: 'B', desc: '' },
    })
    const merge = createNode({
      id: 'merge',
      data: { type: BlockEnum.Code, title: 'Merge', desc: '' },
    })

    const { result } = renderWorkflowFlowHook(() => useWorkflow(), {
      nodes: [start, branchA, branchB, merge],
      // Edges intentionally reversed relative to nodes array order.
      edges: [
        createEdge({ id: 'e2', source: 'start', target: 'branch-b' }),
        createEdge({ id: 'e1', source: 'start', target: 'branch-a' }),
        createEdge({ id: 'e4', source: 'branch-b', target: 'merge' }),
        createEdge({ id: 'e3', source: 'branch-a', target: 'merge' }),
      ],
    })

    expect(result.current.getAfterNodesInSameBranch('start').map((node) => node.id)).toEqual([
      'start',
      'branch-a',
      'merge',
      'branch-b',
    ])
    expect(result.current.getBeforeNodesInSameBranch('merge').map((node) => node.id)).toEqual([
      'branch-b',
      'start',
      'branch-a',
    ])
  })
})

describe('useWorkflowGraph', () => {
  const setup = () => {
    const nodes = [
      createNode({ id: 'a', position: { x: 0, y: 0 } }),
      createNode({ id: 'b', position: { x: 300, y: 0 } }),
    ]
    const { result } = renderWorkflowFlowHook(
      () => ({ graph: useWorkflowGraph(), store: useStoreApi() }),
      { nodes, edges: [] },
    )
    return { nodes, result }
  }

  it('publishes new queries when a connection changes what a node can read', () => {
    const { result } = setup()
    const before = result.current.graph
    expect(before.getBeforeNodesInSameBranch('b')).toEqual([])

    act(() => result.current.store.getState().setEdges([createEdge({ source: 'a', target: 'b' })]))

    const after = result.current.graph
    expect(after.getBeforeNodesInSameBranch).not.toBe(before.getBeforeNodesInSameBranch)
    expect(after.getBeforeNodesInSameBranch('b').map((node) => node.id)).toEqual(['a'])
  })

  it('stays unchanged while nodes are moved, hovered and selected', () => {
    const { nodes, result } = setup()
    const { store } = result.current
    act(() => store.getState().setEdges([createEdge({ source: 'a', target: 'b' })]))
    const before = result.current.graph

    act(() => store.getState().setNodes([{ ...nodes[0]!, position: { x: 40, y: 900 } }, nodes[1]!]))
    act(() =>
      store
        .getState()
        .setNodes([
          { ...nodes[0]!, data: { ...nodes[0]!.data, selected: true, _isEntering: true } },
          nodes[1]!,
        ]),
    )
    act(() =>
      store
        .getState()
        .setEdges(
          store
            .getState()
            .edges.map((edge) => ({ ...edge, data: { _connectedNodeIsHovering: true } })),
        ),
    )

    expect(result.current.graph).toBe(before)
  })

  it('publishes a node that moves past another one or whose configuration changes', () => {
    const { nodes, result } = setup()
    const { store } = result.current

    act(() => store.getState().setNodes([{ ...nodes[0]!, position: { x: 900, y: 0 } }, nodes[1]!]))
    expect(result.current.graph.getNodeById('a')?.position.x).toBe(900)

    act(() =>
      store
        .getState()
        .setNodes([{ ...nodes[0]!, data: { ...nodes[0]!.data, title: 'Renamed' } }, nodes[1]!]),
    )
    expect(result.current.graph.getNodeById('a')?.data.title).toBe('Renamed')
  })
})
