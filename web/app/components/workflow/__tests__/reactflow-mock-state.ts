/**
 * Shared mutable ReactFlow mock state for hook/component tests.
 *
 * Mutate `rfState` in `beforeEach` to configure nodes/edges,
 * then assert on `rfState.setNodes`, `rfState.setEdges`, etc.
 *
 * Usage (one line at top of test file):
 * ```ts
 * vi.mock('reactflow', async () =>
 *   (await import('../../__tests__/reactflow-mock-state')).createReactFlowModuleMock(),
 * )
 * ```
 */
import type { ReactNode } from 'react'
import { createElement, Fragment } from 'react'

type MockNode = {
  id: string
  position: { x: number; y: number }
  width?: number | null
  height?: number | null
  parentId?: string
  data: Record<string, unknown>
}

type MockEdge = {
  id: string
  source: string
  target: string
  sourceHandle?: string
  data: Record<string, unknown>
}

type ReactFlowMockState = {
  nodes: MockNode[]
  edges: MockEdge[]
  transform: [number, number, number]
  setViewport: ReturnType<typeof vi.fn>
  setNodes: ReturnType<typeof vi.fn>
  setEdges: ReturnType<typeof vi.fn>
}

export const rfState: ReactFlowMockState = {
  nodes: [],
  edges: [],
  transform: [0, 0, 1],
  setViewport: vi.fn(),
  setNodes: vi.fn(),
  setEdges: vi.fn(),
}

export function resetReactFlowMockState() {
  rfState.nodes = []
  rfState.edges = []
  rfState.transform = [0, 0, 1]
  rfState.setViewport.mockReset()
  rfState.setNodes.mockReset()
  rfState.setEdges.mockReset()
}

export async function createReactFlowModuleMock() {
  const actual = await vi.importActual<typeof import('reactflow')>('reactflow')
  return {
    ...actual,

    useStoreApi: vi.fn(() => ({
      getState: () => ({
        getNodes: () => rfState.nodes,
        setNodes: rfState.setNodes,
        edges: rfState.edges,
        setEdges: rfState.setEdges,
        transform: rfState.transform,
        nodeInternals: new Map(),
        d3Selection: null,
        d3Zoom: null,
      }),
      setState: vi.fn(),
      subscribe: vi.fn().mockReturnValue(vi.fn()),
    })),

    useReactFlow: vi.fn(() => ({
      setViewport: rfState.setViewport,
      setCenter: vi.fn(),
      fitView: vi.fn(),
      zoomIn: vi.fn(),
      zoomOut: vi.fn(),
      zoomTo: vi.fn(),
      getNodes: () => rfState.nodes,
      getEdges: () => rfState.edges,
      setNodes: rfState.setNodes,
      setEdges: rfState.setEdges,
      getViewport: () => ({ x: 0, y: 0, zoom: 1 }),
      screenToFlowPosition: (pos: { x: number; y: number }) => pos,
      flowToScreenPosition: (pos: { x: number; y: number }) => pos,
      deleteElements: vi.fn(),
      addNodes: vi.fn(),
      addEdges: vi.fn(),
      getNode: vi.fn(),
      toObject: vi
        .fn()
        .mockReturnValue({ nodes: [], edges: [], viewport: { x: 0, y: 0, zoom: 1 } }),
      viewportInitialized: true,
    })),

    useStore: vi.fn().mockReturnValue(null),
    useNodes: vi.fn(() => rfState.nodes),
    useEdges: vi.fn(() => rfState.edges),
    useViewport: vi.fn(() => ({ x: 0, y: 0, zoom: 1 })),
    useOnSelectionChange: vi.fn(),
    useOnViewportChange: vi.fn(),
    useUpdateNodeInternals: vi.fn(() => vi.fn()),
    useNodeId: vi.fn(() => null),

    useNodesState: vi.fn((initial: unknown[] = []) => [initial, vi.fn(), vi.fn()]),
    useEdgesState: vi.fn((initial: unknown[] = []) => [initial, vi.fn(), vi.fn()]),

    ReactFlowProvider: ({ children }: { children?: ReactNode }) =>
      createElement(Fragment, null, children),
    ReactFlow: ({ children }: { children?: ReactNode }) =>
      createElement('div', { 'data-testid': 'reactflow-mock' }, children),
    Background: () => null,
    MiniMap: () => null,
    Controls: () => null,
    Handle: (props: Record<string, unknown>) => createElement('div', props),
    BaseEdge: (props: Record<string, unknown>) => createElement('path', props),
    EdgeLabelRenderer: ({ children }: { children?: ReactNode }) =>
      createElement('div', null, children),
  }
}

export type { MockEdge, MockNode, ReactFlowMockState }
