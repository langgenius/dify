import type { Ref } from 'react'
import type { Edge, Node } from '../types'
import { ContextMenu } from '@langgenius/dify-ui/context-menu'
import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createRef, useImperativeHandle } from 'react'
import { useEdges, useStoreApi } from 'reactflow'
import { createEdge, createNode } from '../__tests__/fixtures'
import { renderWorkflowFlowComponent } from '../__tests__/workflow-test-env'
import { EdgeContextmenu } from '../edge-contextmenu'
import { useEdgesInteractions } from '../hooks/use-edges-interactions'

type EdgeRuntimeState = {
  _hovering?: boolean
  _isBundled?: boolean
}

type NodeRuntimeState = {
  selected?: boolean
  _isBundled?: boolean
}

const getEdgeRuntimeState = (edge?: Edge): EdgeRuntimeState => edge?.data ?? {}

const getNodeRuntimeState = (node?: Node): NodeRuntimeState => node?.data ?? {}

function createFlowNodes() {
  return [createNode({ id: 'n1' }), createNode({ id: 'n2', position: { x: 100, y: 0 } })]
}

function createFlowEdges() {
  return [
    createEdge({
      id: 'e1',
      source: 'n1',
      target: 'n2',
      sourceHandle: 'branch-a',
      data: { _hovering: false },
      selected: true,
    }),
    createEdge({
      id: 'e2',
      source: 'n1',
      target: 'n2',
      sourceHandle: 'branch-b',
      data: { _hovering: false },
    }),
  ]
}

const hooksStoreProps = {
  doSyncWorkflowDraft: vi.fn().mockResolvedValue(undefined),
  accessControl: {
    canEdit: true,
    canRun: true,
    canImportExportDSL: true,
    canReleaseAndVersion: true,
  },
}

const EdgeMenuHarness = ({ flowRef }: { flowRef: Ref<ReturnType<typeof useStoreApi>> }) => {
  const { handleEdgeContextMenu } = useEdgesInteractions()
  const edges = useEdges() as Edge[]
  const flow = useStoreApi()
  useImperativeHandle(flowRef, () => flow, [flow])

  return (
    <div>
      <button
        type="button"
        aria-label="Right-click edge e1"
        onContextMenu={(e) =>
          handleEdgeContextMenu(e, edges.find((edge) => edge.id === 'e1') as never)
        }
      >
        edge-e1
      </button>
      <button
        type="button"
        aria-label="Right-click edge e2"
        onContextMenu={(e) =>
          handleEdgeContextMenu(e, edges.find((edge) => edge.id === 'e2') as never)
        }
      >
        edge-e2
      </button>
      <ContextMenu open>
        <EdgeContextmenu onClose={vi.fn()} />
      </ContextMenu>
    </div>
  )
}

function renderEdgeMenu(options?: {
  nodes?: Node[]
  edges?: Edge[]
  initialStoreState?: Record<string, unknown>
}) {
  const { nodes = createFlowNodes(), edges = createFlowEdges(), initialStoreState } = options ?? {}

  const flowRef = createRef<ReturnType<typeof useStoreApi>>()
  const rendered = renderWorkflowFlowComponent(<EdgeMenuHarness flowRef={flowRef} />, {
    nodes,
    edges,
    initialStoreState,
    historyStore: { nodes, edges },
    hooksStoreProps,
    reactFlowProps: { fitView: false },
  })
  const flow = flowRef.current!
  return {
    ...rendered,
    flow,
    getNodes: (): Node[] => flow.getState().getNodes(),
    getEdges: (): Edge[] => flow.getState().edges,
  }
}

describe('EdgeContextmenu', () => {
  afterEach(() => vi.useRealTimers())

  it('should not render when edge context menu target is absent', () => {
    renderWorkflowFlowComponent(
      <ContextMenu open>
        <EdgeContextmenu onClose={vi.fn()} />
      </ContextMenu>,
      {
        nodes: createFlowNodes(),
        edges: createFlowEdges(),
        hooksStoreProps,
        reactFlowProps: { fitView: false },
      },
    )

    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })

  it('should delete the menu edge and close the menu when another edge is selected', async () => {
    const user = userEvent.setup()
    const { store, getEdges } = renderEdgeMenu({
      edges: [
        createEdge({
          id: 'e1',
          source: 'n1',
          target: 'n2',
          sourceHandle: 'branch-a',
          selected: true,
          data: { _hovering: false },
        }),
        createEdge({
          id: 'e2',
          source: 'n1',
          target: 'n2',
          sourceHandle: 'branch-b',
          selected: false,
          data: { _hovering: false },
        }),
      ],
      initialStoreState: {
        contextMenuTarget: { type: 'edge', edgeId: 'e2' },
      },
    })

    const deleteAction = await screen.findByRole('menuitem', { name: /common\.operation\.delete/i })

    await user.click(deleteAction)

    await waitFor(() => {
      const edges = getEdges()
      expect(edges).toHaveLength(1)
      expect(edges[0]).toMatchObject({ id: 'e1', selected: true })
      expect(store.getState().contextMenuTarget).toBeUndefined()
      expect(screen.queryByRole('menu')).not.toBeInTheDocument()
    })
  })

  it('should not render the menu when the referenced edge no longer exists', () => {
    renderWorkflowFlowComponent(
      <ContextMenu open>
        <EdgeContextmenu onClose={vi.fn()} />
      </ContextMenu>,
      {
        nodes: createFlowNodes(),
        edges: createFlowEdges(),
        initialStoreState: {
          contextMenuTarget: { type: 'edge', edgeId: 'missing-edge' },
        },
        hooksStoreProps,
        reactFlowProps: { fitView: false },
      },
    )

    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })

  it('should delete the right-clicked edge and retain undoable history', async () => {
    const { store, getEdges } = renderEdgeMenu()

    fireEvent.contextMenu(screen.getByRole('button', { name: 'Right-click edge e2' }), {
      clientX: 320,
      clientY: 180,
    })

    const deleteItem = await screen.findByRole('menuitem', { name: /common\.operation\.delete/i })
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const timedUser = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    await timedUser.click(deleteItem)
    await act(async () => vi.advanceTimersByTimeAsync(500))
    vi.useRealTimers()

    await waitFor(() => {
      expect(screen.queryByRole('menu')).not.toBeInTheDocument()
      expect(getEdges().map((edge) => edge.id)).toEqual(['e1'])
    })
    expect(store.getState().workflowHistory).toMatchObject({
      workflowHistoryEvent: 'EdgeDelete',
      edges: [expect.objectContaining({ id: 'e1', selected: false })],
    })
    expect(store.temporal.getState().pastStates).toHaveLength(1)
    act(() => store.temporal.getState().undo())
    expect(store.getState().workflowHistory.edges.map((edge) => edge.id)).toEqual(['e1', 'e2'])
    act(() => store.temporal.getState().redo())
    expect(store.getState().workflowHistory.edges.map((edge) => edge.id)).toEqual(['e1'])
  })

  it.each([
    ['Delete', 'Delete'],
    ['Backspace', 'Backspace'],
  ])(
    'should delete the right-clicked edge with %s after switching from a selected node',
    async (_, key) => {
      const user = userEvent.setup()
      const { getNodes, getEdges } = renderEdgeMenu({
        nodes: [
          createNode({
            id: 'n1',
            selected: true,
            data: { selected: true, _isBundled: true },
          }),
          createNode({
            id: 'n2',
            position: { x: 100, y: 0 },
          }),
        ],
      })

      fireEvent.contextMenu(screen.getByRole('button', { name: 'Right-click edge e2' }), {
        clientX: 240,
        clientY: 120,
      })

      expect(await screen.findByRole('menu')).toBeInTheDocument()

      const item = screen.getByRole('menuitem', { name: /common\.operation\.delete/i })
      act(() => item.focus())
      await user.keyboard(`{${key}}`)

      await waitFor(() => {
        expect(screen.queryByRole('menu')).not.toBeInTheDocument()
        expect(getEdges().map((edge) => edge.id)).toEqual(['e1'])
        expect(getNodes().map((node) => node.id)).toEqual(['n1', 'n2'])
        expect(
          getNodes().every((node) => !node.selected && !getNodeRuntimeState(node).selected),
        ).toBe(true)
      })
    },
  )

  it('should keep bundled multi-selection nodes intact when delete runs after right-clicking an edge', async () => {
    const user = userEvent.setup()
    const { getNodes, getEdges } = renderEdgeMenu({
      nodes: [
        createNode({
          id: 'n1',
          selected: true,
          data: { selected: true, _isBundled: true },
        }),
        createNode({
          id: 'n2',
          position: { x: 100, y: 0 },
          selected: true,
          data: { selected: true, _isBundled: true },
        }),
      ],
    })

    fireEvent.contextMenu(screen.getByRole('button', { name: 'Right-click edge e1' }), {
      clientX: 200,
      clientY: 100,
    })

    expect(await screen.findByRole('menu')).toBeInTheDocument()

    const item = screen.getByRole('menuitem', { name: /common\.operation\.delete/i })
    act(() => item.focus())
    await user.keyboard('{Delete}')

    await waitFor(() => {
      expect(screen.queryByRole('menu')).not.toBeInTheDocument()
      expect(getEdges().map((edge) => edge.id)).toEqual(['e2'])
      expect(getNodes()).toHaveLength(2)
      expect(
        getNodes().every(
          (node) =>
            !node.selected &&
            !getNodeRuntimeState(node).selected &&
            !getNodeRuntimeState(node)._isBundled,
        ),
      ).toBe(true)
    })
  })

  it('should retarget the menu and selected edge when right-clicking a different edge', async () => {
    const { getEdges } = renderEdgeMenu()
    const edgeOneButton = screen.getByLabelText('Right-click edge e1')
    const edgeTwoButton = screen.getByLabelText('Right-click edge e2')

    fireEvent.contextMenu(edgeOneButton, {
      clientX: 80,
      clientY: 60,
    })
    expect(await screen.findByRole('menu')).toBeInTheDocument()

    fireEvent.contextMenu(edgeTwoButton, {
      clientX: 360,
      clientY: 240,
    })

    await waitFor(() => {
      expect(screen.getAllByRole('menu')).toHaveLength(1)
      expect(getEdges().find((edge) => edge.id === 'e1')?.selected).toBe(false)
      expect(getEdges().find((edge) => edge.id === 'e2')?.selected).toBe(true)
      expect(getEdges().every((edge) => !getEdgeRuntimeState(edge)._isBundled)).toBe(true)
    })
  })

  it('should hide the menu when the target edge disappears after opening it', async () => {
    const { flow } = renderEdgeMenu()

    fireEvent.contextMenu(screen.getByRole('button', { name: 'Right-click edge e1' }), {
      clientX: 160,
      clientY: 100,
    })
    expect(await screen.findByRole('menu')).toBeInTheDocument()

    act(() => {
      const { edges, setEdges } = flow.getState()
      setEdges(edges.filter((edge) => edge.id !== 'e1'))
    })

    await waitFor(() => {
      expect(screen.queryByRole('menu')).not.toBeInTheDocument()
    })
  })
  it('does not delete an edge when the canvas becomes readonly after opening the menu', async () => {
    const user = userEvent.setup()
    const { store, getEdges } = renderEdgeMenu()
    fireEvent.contextMenu(screen.getByRole('button', { name: 'Right-click edge e2' }))
    const item = await screen.findByRole('menuitem', { name: /common.operation.delete/ })
    act(() => {
      store.setState({ canvasReadOnly: true })
      item.focus()
    })
    await user.keyboard('{Delete}')
    expect(getEdges().map((edge) => edge.id)).toEqual(['e1', 'e2'])
    await user.click(item)
    expect(getEdges().map((edge) => edge.id)).toEqual(['e1', 'e2'])
    vi.useFakeTimers({ shouldAdvanceTime: true })
    await act(async () => vi.advanceTimersByTimeAsync(500))
    vi.useRealTimers()
    expect(store.temporal.getState().pastStates).toEqual([])
    expect(store.getState().workflowHistory.edges.map((edge) => edge.id)).toEqual(['e1', 'e2'])
  })
})
