import type { ReactFlowInstance } from 'reactflow'
import type { SnippetWorkflow } from '@/types/snippet'
import { act, screen, waitFor } from '@testing-library/react'
import { createRef, useImperativeHandle } from 'react'
import ReactFlow, { ReactFlowProvider, useEdgesState, useNodesState, useReactFlow } from 'reactflow'
import { createStartNode } from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowComponent } from '@/app/components/workflow/__tests__/workflow-test-env'
import { CUSTOM_NODE } from '@/app/components/workflow/constants'
import { useWorkflowDataUpdateSubscription } from '@/app/components/workflow/hooks/use-workflow-data-update-subscription'
import { toast } from '@/app/notifications'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { PipelineInputVarType } from '@/models/pipeline'
import { createHttpError } from '@/service/http-error'
import { createDeferred } from '@/test/deferred'
import { useSnippetDraftStore } from '../../draft-store'
import { useSnippetRefreshDraft } from '../use-snippet-refresh-draft'

const nodeTypes = {
  [CUSTOM_NODE]: ({ data }: { data: { title?: string } }) => <div>{data.title}</div>,
}

const { fetchDraft } = vi.hoisted(() => ({
  fetchDraft: vi.fn<() => Promise<SnippetWorkflow | undefined>>(),
}))
vi.mock('@/service/snippet-queries', () => ({ fetchSnippetDraftWorkflow: fetchDraft }))
vi.mock('@/service/workflow', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/workflow')>()),
  fetchAllInspectVars: async () => [],
}))

const initialFields = [
  {
    type: PipelineInputVarType.textInput,
    label: 'Query',
    variable: 'query',
    required: true,
  },
]
const localNodes = [
  createStartNode({
    id: 'local',
    width: 240,
    height: 100,
    data: { title: 'Local draft', variables: [] },
  }),
]
const localViewport = { x: 80, y: 60, zoom: 0.8 }

function setup() {
  const refresh = createRef<ReturnType<typeof useSnippetRefreshDraft>>()
  const flow = createRef<ReactFlowInstance>()
  function Refresh() {
    const [nodes, setNodes] = useNodesState(localNodes)
    const [edges, setEdges] = useEdgesState([])
    useWorkflowDataUpdateSubscription({ setNodes, setEdges })
    const hook = useSnippetRefreshDraft('snippet-1')
    const canvas = useReactFlow()
    useImperativeHandle(refresh, () => hook, [hook])
    useImperativeHandle(flow, () => canvas, [canvas])
    return (
      <div style={{ width: 800, height: 600 }}>
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          defaultViewport={localViewport}
        />
      </div>
    )
  }
  // Mount the production event subscriber: emitting an update must replace the displayed graph.
  const view = renderWorkflowComponent(
    <EventEmitterContextProvider>
      <ReactFlowProvider>
        <Refresh />
      </ReactFlowProvider>
    </EventEmitterContextProvider>,
    {
      resource: { kind: 'snippet', snippetId: 'snippet-1' },
      initialStoreState: { syncWorkflowDraftHash: 'existing-hash', draftUpdatedAt: 1000 },
    },
  )
  return { ...view, refresh, flow }
}

beforeEach(() => {
  fetchDraft.mockReset()
  useSnippetDraftStore.getState().setInputFields(initialFields)
  vi.stubGlobal(
    'fetch',
    vi.fn(() => {
      throw new Error('Unexpected network request')
    }),
  )
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

it('keeps syncing until the draft arrives, then replaces canvas, fields and version state', async () => {
  const pending = createDeferred<SnippetWorkflow>()
  const draft: SnippetWorkflow = {
    id: 'draft-1',
    graph: {
      nodes: [
        createStartNode({
          id: 'saved',
          width: 240,
          height: 100,
          data: { title: 'Saved draft', variables: [] },
        }),
      ],
      edges: [],
      viewport: { x: 10, y: 20, zoom: 1.2 },
    },
    features: {},
    input_fields: [],
    hash: 'draft-hash',
    created_at: 1_712_300_000,
    updated_at: 1_712_345_678,
  }
  fetchDraft.mockReturnValueOnce(pending.promise)
  const onSuccess = vi.fn()
  const { refresh, flow, store } = setup()
  expect(await screen.findByText('Local draft')).toBeInTheDocument()

  act(() => refresh.current!.handleRefreshWorkflowDraft(onSuccess))
  expect(store.getState().isSyncingWorkflowDraft).toBe(true)
  expect(onSuccess).not.toHaveBeenCalled()
  expect(useSnippetDraftStore.getState().inputFields).toEqual(initialFields)
  expect(flow.current!.getNodes().map((node) => node.id)).toEqual(['local'])
  await act(async () => pending.resolve(draft))

  expect(await screen.findByText('Saved draft')).toBeInTheDocument()
  expect(screen.queryByText('Local draft')).not.toBeInTheDocument()
  await waitFor(() => expect(flow.current!.getViewport()).toEqual(draft.graph.viewport))
  expect(flow.current!.getNodes()).toMatchObject([
    {
      id: 'saved',
      data: { title: 'Saved draft', _connectedSourceHandleIds: [], _connectedTargetHandleIds: [] },
    },
  ])
  expect(store.getState().isSyncingWorkflowDraft).toBe(false)
  expect(fetchDraft).toHaveBeenCalledExactlyOnceWith('snippet-1')
  expect(useSnippetDraftStore.getState().inputFields).toEqual([])
  expect(store.getState().syncWorkflowDraftHash).toBe('draft-hash')
  expect(store.getState().draftUpdatedAt).toBe(1_712_345_678_000)
  expect(onSuccess).toHaveBeenCalledExactlyOnceWith(draft)
})

it('finishes without replacing editor state when no draft exists yet', async () => {
  fetchDraft.mockResolvedValueOnce(undefined)
  const onSuccess = vi.fn()
  const { refresh, flow, store } = setup()
  expect(await screen.findByText('Local draft')).toBeInTheDocument()
  act(() => refresh.current!.handleRefreshWorkflowDraft(onSuccess))
  await waitFor(() => expect(store.getState().isSyncingWorkflowDraft).toBe(false))

  expect(flow.current!.getNodes()).toMatchObject(localNodes)
  expect(flow.current!.getViewport()).toEqual(localViewport)
  expect(screen.getByText('Local draft')).toBeInTheDocument()
  expect(useSnippetDraftStore.getState().inputFields).toEqual(initialFields)
  expect(store.getState().syncWorkflowDraftHash).toBe('existing-hash')
  expect(store.getState().draftUpdatedAt).toBe(1000)
  expect(onSuccess).not.toHaveBeenCalled()
})

it('reports a failed refresh and keeps the local draft', async () => {
  const toastError = vi.spyOn(toast, 'error')
  fetchDraft.mockRejectedValueOnce(
    createHttpError(
      { status: 500, statusText: '', headers: new Headers() },
      { message: 'Draft unavailable' },
    ),
  )
  const onSuccess = vi.fn()
  const { refresh, store } = setup()
  expect(await screen.findByText('Local draft')).toBeInTheDocument()
  act(() => refresh.current!.handleRefreshWorkflowDraft(onSuccess))

  await waitFor(() => expect(toastError).toHaveBeenCalledExactlyOnceWith('Draft unavailable'))
  expect(store.getState().isSyncingWorkflowDraft).toBe(false)
  expect(screen.getByText('Local draft')).toBeInTheDocument()
  expect(store.getState().syncWorkflowDraftHash).toBe('existing-hash')
  expect(onSuccess).not.toHaveBeenCalled()
})
