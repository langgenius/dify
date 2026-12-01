import type { ReactNode } from 'react'
import { act, renderHook, waitFor } from '@testing-library/react'
import { createElement } from 'react'
import ReactFlow, { ReactFlowProvider } from 'reactflow'
import { createExternalAgentWorkflowPreviewData } from '@/features/agent-v2/external-agent/workflow-preview/defaults'
import { createExternalAgentAsset } from '@/test/console/external-agents'
import { createEdge, createNode } from '../../__tests__/fixtures'
import { renderWorkflowFlowHook } from '../../__tests__/workflow-test-env'
import { BlockEnum } from '../../types'
import {
  registerCollaborativeDraftSync,
  useCollaborativeWorkflow,
} from '../use-collaborative-workflow'

const mocks = vi.hoisted(() => {
  const readyCallbacks: Array<(isReady: boolean) => void> = []
  const canApplyLocalGraphMutation = vi.fn()
  return {
    canApplyLocalGraphMutation,
    // The workflow/session the manager is currently connected to. Tests
    // drive it to simulate navigating to another workflow while the hook
    // stays mounted.
    getCurrentAppId: vi.fn(() => 'workflow-a'),
    setNodes: vi.fn(),
    setEdges: vi.fn(),
    // Mirrors the real manager: the callback runs immediately with the
    // current readiness, and again whenever readiness changes.
    onGraphReadyChange: vi.fn((callback: (isReady: boolean) => void) => {
      readyCallbacks.push(callback)
      callback(canApplyLocalGraphMutation())
      return () => {
        const index = readyCallbacks.indexOf(callback)
        if (index !== -1) readyCallbacks.splice(index, 1)
      }
    }),
    readyCallbacks,
  }
})
vi.mock('../../collaboration/core/collaboration-manager', () => ({ collaborationManager: mocks }))

const emitGraphReady = (isReady: boolean) => {
  mocks.readyCallbacks.forEach((callback) => callback(isReady))
}

beforeEach(() => {
  mocks.readyCallbacks.length = 0
  mocks.canApplyLocalGraphMutation.mockReset()
  mocks.getCurrentAppId.mockReset()
  mocks.getCurrentAppId.mockReturnValue('workflow-a')
  mocks.setNodes.mockClear()
  mocks.setEdges.mockClear()
  mocks.onGraphReadyChange.mockClear()
})

const oldNode = createNode({ id: 'old-node', data: { title: 'Old', selected: true } })
const newNode = createNode({ id: 'new-node', data: { title: 'New', selected: true } })
const oldEdge = createEdge({
  id: 'old-edge',
  source: 'old-node',
  target: 'target',
  data: { _connectedNodeIsSelected: true },
})
const newEdge = createEdge({
  id: 'new-edge',
  source: 'new-node',
  target: 'target',
  data: { _connectedNodeIsSelected: true },
})
const setup = (hooksStoreProps?: { doSyncWorkflowDraft: () => Promise<void> }) =>
  renderWorkflowFlowHook(() => useCollaborativeWorkflow(), {
    nodes: [oldNode, createNode({ id: 'target' })],
    edges: [oldEdge],
    ...(hooksStoreProps ? { hooksStoreProps } : {}),
  })

// The draft-sync owner (useNodesSyncDraft) calls this hook from above
// HooksStoreContextProvider, so the hook must also work with no provider
// in the tree. This setup mirrors that position: ReactFlow only.
const setupWithoutHooksStore = () =>
  renderHook(() => useCollaborativeWorkflow(), {
    wrapper: ({ children }: { children: ReactNode }) =>
      createElement(
        ReactFlowProvider,
        null,
        createElement(
          'div',
          { style: { width: 800, height: 600 } },
          createElement(ReactFlow, {
            fitView: true,
            nodes: [oldNode, createNode({ id: 'target' })],
            edges: [oldEdge],
          }),
          children,
        ),
      ),
  })

it('holds local mutations until ready while still accepting graph imports', async () => {
  mocks.canApplyLocalGraphMutation.mockReturnValue(false)
  const { result } = setup()
  await waitFor(() =>
    expect(result.current.getState().nodes.map((node) => node.id)).toEqual(['old-node', 'target']),
  )
  act(() => {
    expect(result.current.setNodes([newNode])).toBe(false)
    expect(result.current.setEdges([newEdge])).toBe(false)
  })
  expect(result.current.getState().nodes.map((node) => node.id)).toEqual(['old-node', 'target'])
  expect(result.current.getState().edges).toMatchObject([oldEdge])
  act(() => {
    expect(result.current.setNodes([newNode], false)).toBe(true)
    expect(result.current.setEdges([newEdge], false)).toBe(true)
  })
  expect(result.current.getState().nodes).toMatchObject([newNode])
  expect(result.current.getState().edges).toMatchObject([newEdge])
  expect(mocks.setNodes).not.toHaveBeenCalled()
  expect(mocks.setEdges).not.toHaveBeenCalled()

  // Drain the held edits so they do not leak into other tests.
  mocks.canApplyLocalGraphMutation.mockReturnValue(true)
  act(() => emitGraphReady(true))
  expect(result.current.getState().nodes).toMatchObject([newNode])
  expect(result.current.getState().edges).toMatchObject([newEdge])
})

it('updates the local graph while stripping selection state from broadcasts', async () => {
  mocks.canApplyLocalGraphMutation.mockReturnValue(true)
  const { result } = setup()
  await waitFor(() => expect(result.current.getState().nodes).toHaveLength(2))
  act(() => {
    expect(result.current.setNodes([newNode], true, 'user-edit')).toBe(true)
    expect(result.current.setEdges([newEdge])).toBe(true)
  })
  expect(result.current.getState().nodes).toMatchObject([newNode])
  expect(result.current.getState().edges).toMatchObject([newEdge])
  expect(mocks.setNodes).toHaveBeenCalledTimes(1)
  const [before, after, source] = mocks.setNodes.mock.calls[0]!
  expect(before).toMatchObject([{ id: 'old-node', data: { title: 'Old' } }, { id: 'target' }])
  expect(after).toMatchObject([{ id: 'new-node', data: { title: 'New' } }])
  expect(before[0].data).not.toHaveProperty('selected')
  expect(after[0].data).not.toHaveProperty('selected')
  expect(source).toBe('user-edit')
  expect(mocks.setEdges).toHaveBeenCalledTimes(1)
  const [previousEdges, nextEdges] = mocks.setEdges.mock.calls[0]!
  expect(previousEdges).toMatchObject([{ id: 'old-edge', source: 'old-node', target: 'target' }])
  expect(nextEdges).toMatchObject([{ id: 'new-edge', source: 'new-node', target: 'target' }])
  expect(previousEdges[0].data).not.toHaveProperty('_connectedNodeIsSelected')
  expect(nextEdges[0].data).not.toHaveProperty('_connectedNodeIsSelected')
})

it('replays local edits made while the session was not ready once it becomes ready', async () => {
  mocks.canApplyLocalGraphMutation.mockReturnValue(false)
  const syncMock = vi.fn().mockResolvedValue(undefined)
  const { result } = setup({ doSyncWorkflowDraft: syncMock })
  await waitFor(() =>
    expect(result.current.getState().nodes.map((node) => node.id)).toEqual(['old-node', 'target']),
  )

  // Edit a node (e.g. typing an LLM prompt) and an edge while the session
  // is not ready. The target node object is reused so it is not itself an
  // edit, proving the replay leaves untouched nodes alone.
  const targetNode = result.current.getState().nodes.find((node) => node.id === 'target')!
  const editedNode = createNode({ id: 'old-node', data: { title: 'Edited' } })
  act(() => {
    result.current.setNodes([editedNode, targetNode])
    result.current.setEdges([newEdge])
  })
  // Held, not applied: the store still shows the pre-edit graph.
  expect(result.current.getState().nodes[0]?.data).toMatchObject({ title: 'Old' })
  expect(result.current.getState().edges).toMatchObject([oldEdge])
  expect(mocks.setNodes).not.toHaveBeenCalled()
  expect(mocks.setEdges).not.toHaveBeenCalled()

  // A snapshot import lands before the session is ready (e.g. the server
  // graph arriving on reconnect). It must not wipe the held edit, and the
  // replay must not clobber the imported target node.
  const importedTarget = createNode({ id: 'target', data: { title: 'Imported' } })
  act(() => {
    result.current.setNodes([oldNode, importedTarget], false)
  })
  expect(result.current.getState().nodes[1]?.data).toMatchObject({ title: 'Imported' })

  // The session becomes ready: the held edits land in the store and the
  // CRDT, and a draft sync persists them.
  mocks.canApplyLocalGraphMutation.mockReturnValue(true)
  act(() => emitGraphReady(true))
  expect(result.current.getState().nodes).toMatchObject([
    { id: 'old-node', data: { title: 'Edited' } },
    { id: 'target', data: { title: 'Imported' } },
  ])
  expect(result.current.getState().edges).toMatchObject([newEdge])
  expect(mocks.setNodes).toHaveBeenCalledTimes(1)
  const [before, after, source] = mocks.setNodes.mock.calls[0]!
  expect(before).toMatchObject([
    { id: 'old-node', data: { title: 'Old' } },
    { id: 'target', data: { title: 'Imported' } },
  ])
  expect(after).toMatchObject([
    { id: 'old-node', data: { title: 'Edited' } },
    { id: 'target', data: { title: 'Imported' } },
  ])
  expect(before[0].data).not.toHaveProperty('selected')
  expect(source).toBe('use-collaborative-workflow:replay-pending-nodes')
  expect(mocks.setEdges).toHaveBeenCalledTimes(1)
  const [previousEdges, nextEdges] = mocks.setEdges.mock.calls[0]!
  expect(previousEdges).toMatchObject([{ id: 'old-edge' }])
  expect(nextEdges).toMatchObject([{ id: 'new-edge' }])
  expect(syncMock).toHaveBeenCalledTimes(1)
})

it('drops held edits when the workflow changes before the session becomes ready', async () => {
  mocks.canApplyLocalGraphMutation.mockReturnValue(false)
  const syncMock = vi.fn().mockResolvedValue(undefined)
  const { result } = setup({ doSyncWorkflowDraft: syncMock })
  await waitFor(() =>
    expect(result.current.getState().nodes.map((node) => node.id)).toEqual(['old-node', 'target']),
  )

  // Edit in workflow A while the session is not ready: the edit is held.
  const targetNode = result.current.getState().nodes.find((node) => node.id === 'target')!
  const editedNode = createNode({ id: 'old-node', data: { title: 'Edited in A' } })
  act(() => {
    result.current.setNodes([editedNode, targetNode])
    result.current.setEdges([newEdge])
  })
  expect(result.current.getState().nodes[0]?.data).toMatchObject({ title: 'Old' })
  expect(result.current.getState().edges).toMatchObject([oldEdge])

  // The user navigates to workflow B (the hook stays mounted) and B's
  // session becomes ready. A's held edits must not land on B's graph.
  mocks.getCurrentAppId.mockReturnValue('workflow-b')
  mocks.canApplyLocalGraphMutation.mockReturnValue(true)
  act(() => emitGraphReady(true))

  expect(result.current.getState().nodes).toMatchObject([
    { id: 'old-node', data: { title: 'Old' } },
    { id: 'target' },
  ])
  expect(result.current.getState().edges).toMatchObject([oldEdge])
  expect(mocks.setNodes).not.toHaveBeenCalled()
  expect(mocks.setEdges).not.toHaveBeenCalled()
  expect(syncMock).not.toHaveBeenCalled()
})

it('does not replay held edits from another workflow when the next edit lands', async () => {
  mocks.canApplyLocalGraphMutation.mockReturnValue(false)
  const { result } = setup()
  await waitFor(() =>
    expect(result.current.getState().nodes.map((node) => node.id)).toEqual(['old-node', 'target']),
  )

  // Edit in workflow A while the session is not ready: the edit is held.
  const targetNode = result.current.getState().nodes.find((node) => node.id === 'target')!
  const editedNodeA = createNode({ id: 'old-node', data: { title: 'Edited in A' } })
  act(() => {
    result.current.setNodes([editedNodeA, targetNode])
    result.current.setEdges([newEdge])
  })

  // The user navigates to workflow B, whose session is ready, and edits there.
  mocks.getCurrentAppId.mockReturnValue('workflow-b')
  mocks.canApplyLocalGraphMutation.mockReturnValue(true)
  const editedNodeB = createNode({ id: 'old-node', data: { title: 'Edited in B' } })
  act(() => {
    result.current.setNodes([editedNodeB, targetNode])
  })

  // Only B's edit reaches the graph and the broadcast; A's held edit is dropped.
  expect(result.current.getState().nodes).toMatchObject([
    { id: 'old-node', data: { title: 'Edited in B' } },
    { id: 'target' },
  ])
  expect(result.current.getState().edges).toMatchObject([oldEdge])
  expect(mocks.setNodes).toHaveBeenCalledTimes(1)
  const [before, after] = mocks.setNodes.mock.calls[0]!
  expect(before).toMatchObject([{ id: 'old-node', data: { title: 'Old' } }, { id: 'target' }])
  expect(after).toMatchObject([
    { id: 'old-node', data: { title: 'Edited in B' } },
    { id: 'target' },
  ])
  expect(mocks.setEdges).not.toHaveBeenCalled()
})

it('broadcasts external agent configuration and its connections through edits', async () => {
  mocks.canApplyLocalGraphMutation.mockReturnValue(true)
  const { result } = setup()
  await waitFor(() => expect(result.current.getState().nodes).toHaveLength(2))
  const originalNodes = result.current.getState().nodes
  const externalAgent = createNode({
    id: 'external-agent',
    data: {
      type: BlockEnum.Agent,
      ...createExternalAgentWorkflowPreviewData(createExternalAgentAsset()),
      agent_task: 'Review {{#old-node.contract#}}.',
    },
  })
  const connection = createEdge({
    id: 'external-agent-connection',
    source: oldNode.id,
    target: externalAgent.id,
  })
  act(() => {
    result.current.setNodes([...originalNodes, externalAgent])
    result.current.setEdges([oldEdge, connection])
  })
  expect(mocks.setNodes).toHaveBeenLastCalledWith(
    [expect.objectContaining({ id: oldNode.id }), expect.objectContaining({ id: 'target' })],
    [
      expect.objectContaining({ id: oldNode.id }),
      expect.objectContaining({ id: 'target' }),
      expect.objectContaining(externalAgent),
    ],
    expect.any(String),
  )
  expect(mocks.setEdges).toHaveBeenLastCalledWith(
    [expect.objectContaining({ id: oldEdge.id })],
    [expect.objectContaining({ id: oldEdge.id }), expect.objectContaining(connection)],
  )

  const editedAgent = {
    ...externalAgent,
    data: {
      ...externalAgent.data,
      agent_task: 'Summarize the contract risks.',
      external_wait: {
        enabled: true,
        wait_seconds: 1200,
        on_timeout: 'request_cancellation',
        additional_retries: 2,
        retry_interval_seconds: 30,
      },
    },
  }
  act(() => {
    result.current.setNodes([...originalNodes, editedAgent])
  })
  expect(mocks.setNodes).toHaveBeenLastCalledWith(
    expect.arrayContaining([expect.objectContaining(externalAgent)]),
    expect.arrayContaining([expect.objectContaining(editedAgent)]),
    expect.any(String),
  )
})

it('replays and syncs above the hooks store provider through the registered sync', async () => {
  mocks.canApplyLocalGraphMutation.mockReturnValue(false)
  const syncMock = vi.fn().mockResolvedValue(undefined)
  const unregister = registerCollaborativeDraftSync(syncMock)
  const { result, unmount } = setupWithoutHooksStore()
  try {
    await waitFor(() =>
      expect(result.current.getState().nodes.map((node) => node.id)).toEqual([
        'old-node',
        'target',
      ]),
    )

    const targetNode = result.current.getState().nodes.find((node) => node.id === 'target')!
    const editedNode = createNode({ id: 'old-node', data: { title: 'Edited' } })
    act(() => {
      result.current.setNodes([editedNode, targetNode])
    })
    expect(result.current.getState().nodes[0]?.data).toMatchObject({ title: 'Old' })

    mocks.canApplyLocalGraphMutation.mockReturnValue(true)
    act(() => emitGraphReady(true))
    expect(result.current.getState().nodes).toMatchObject([
      { id: 'old-node', data: { title: 'Edited' } },
      { id: 'target' },
    ])
    expect(syncMock).toHaveBeenCalledTimes(1)
  } finally {
    unregister()
    unmount()
  }
})
