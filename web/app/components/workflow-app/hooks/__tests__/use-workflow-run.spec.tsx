import type { ReactNode } from 'react'
import type { EnvironmentVariable } from '@/app/components/workflow/types'
import type { EventEmitterValue } from '@/context/event-emitter'
import type {
  NodeFinishedResponse,
  NodeStartedResponse,
  WorkflowFinishedResponse,
  WorkflowPausedResponse,
  WorkflowStartedResponse,
} from '@/types/workflow'
import { act, renderHook, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import ReactFlow, { ReactFlowProvider, useReactFlow } from 'reactflow'
import { assert } from 'vite-plus/test'
import { createFeaturesStore, FeaturesContext } from '@/app/components/base/features/store'
import {
  createEdge,
  createNode,
  createNodeTracing,
} from '@/app/components/workflow/__tests__/fixtures'
import { createTestWorkflowStore } from '@/app/components/workflow/__tests__/workflow-test-env'
import { CUSTOM_NODE, WORKFLOW_DATA_UPDATE } from '@/app/components/workflow/constants'
import DatasetsDetailProvider from '@/app/components/workflow/datasets-detail-store/provider'
import { EditorResourceScope } from '@/app/components/workflow/editor-resource/provider'
import Header from '@/app/components/workflow/header'
import { TriggerType } from '@/app/components/workflow/header/test-run-menu.types'
import { createHooksStore, HooksStoreContext } from '@/app/components/workflow/hooks-store/store'
import CustomNode from '@/app/components/workflow/nodes'
import humanInput from '@/app/components/workflow/nodes/human-input/default'
import { useChat } from '@/app/components/workflow/panel/debug-and-preview/hooks'
import WorkflowPreview from '@/app/components/workflow/panel/workflow-preview'
import { useStore, WorkflowContext } from '@/app/components/workflow/store/workflow'
import {
  BlockEnum,
  NodeRunningStatus,
  WorkflowRunningStatus,
} from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
import { useEventEmitterContextContext } from '@/context/event-emitter'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { consoleQuery } from '@/service/console'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import {
  createConsoleQueryClient,
  createConsoleQueryWrapper,
  seedAppDetail,
  seedAppDslVersion,
} from '@/test/console/query-data'
import { seedToolProviders } from '@/test/console/tool-providers'
import { createDeferred } from '@/test/deferred'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createFileUploadConfigFixture } from '@/test/fixtures/file-upload-config'
import { createHumanInputFormFixture } from '@/test/fixtures/workflow-process'
import { createWorkflowResponseFixture } from '@/test/fixtures/workflow-response'
import { createTestNavigation } from '@/test/navigation'
import { useWorkflowRun } from '../use-workflow-run'

const navigation = createTestNavigation({ url: '/app/app-1/workflow' })

const api = vi.hoisted(() => ({
  runDetail:
    vi.fn<typeof import('@/service/console').consoleClient.apps.byAppId.workflowRuns.byRunId.get>(),
  executions:
    vi.fn<
      typeof import('@/service/console').consoleClient.apps.byAppId.workflowRuns.byRunId.nodeExecutions.get
    >(),
  sync: vi.fn<typeof import('@/service/console').consoleClient.apps.byAppId.workflows.draft.post>(),
  // Spies on the real stream consumer so the run callbacks can be driven directly.
  streamEvents: vi.fn<typeof import('@/service/event-stream').streamEvents>(),
  run: vi.fn<
    typeof import('@/service/console').consoleClient.apps.byAppId.workflows.draft.run.post
  >(),
  chatRun:
    vi.fn<
      typeof import('@/service/console').consoleClient.apps.byAppId.advancedChat.workflows.draft.run.post
    >(),
  triggerRun:
    vi.fn<
      typeof import('@/service/console').consoleClient.apps.byAppId.workflows.draft.trigger.run.post
    >(),
  triggerRunAll:
    vi.fn<
      typeof import('@/service/console').consoleClient.apps.byAppId.workflows.draft.trigger.runAll.post
    >(),
  events:
    vi.fn<typeof import('@/service/console').consoleClient.workflow.byWorkflowRunId.events.get>(),
  stop: vi.fn<
    typeof import('@/service/console').consoleClient.apps.byAppId.workflowRuns.tasks.byTaskId.stop.post
  >(),
  inspect: vi.fn<typeof import('@/service/workflow').fetchAllInspectVars>(),
  track: vi.fn<typeof import('@/app/components/base/amplitude/utils').trackEvent>(),
  playAudio: vi.fn(),
  getAudioPlayer: vi.fn(),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.byAppId.workflowRuns.get': async () => ({
        data: [{ id: 'older-run', status: 'succeeded', finished_at: 120 }],
        has_more: false,
        limit: 10,
      }),
      'apps.byAppId.workflowRuns.tasks.byTaskId.stop.post': api.stop,
      'apps.byAppId.workflowRuns.byRunId.get': api.runDetail,
      'apps.byAppId.workflowRuns.byRunId.nodeExecutions.get': api.executions,
      'apps.byAppId.workflows.draft.systemVariables.get': async () => ({ items: [] }),
      'apps.byAppId.workflows.draft.conversationVariables.get': async () => ({ items: [] }),
      'apps.byAppId.workflows.draft.environmentVariables.get': async () => ({ items: [] }),
    }),
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'apps.byAppId.workflows.draft.post': api.sync,
      'apps.byAppId.workflows.draft.run.post': api.run,
      'apps.byAppId.advancedChat.workflows.draft.run.post': api.chatRun,
      'apps.byAppId.workflows.draft.trigger.run.post': api.triggerRun,
      'apps.byAppId.workflows.draft.trigger.runAll.post': api.triggerRunAll,
      'workflow.byWorkflowRunId.events.get': api.events,
    }),
  }
})
vi.mock('@/service/event-stream', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/event-stream')>()
  api.streamEvents.mockImplementation(actual.streamEvents)
  return { ...actual, streamEvents: api.streamEvents }
})
vi.mock('@/service/workflow', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/workflow')>()),
  fetchAllInspectVars: api.inspect,
}))
vi.mock('@/app/components/base/amplitude/utils', () => ({ trackEvent: api.track }))
vi.mock('@/app/components/base/audio-btn/audio.player.manager', () => ({
  AudioPlayerManager: {
    getInstance: () => ({ getAudioPlayer: api.getAudioPlayer, resetMsgId: vi.fn() }),
  },
}))

const environment: EnvironmentVariable = {
  id: 'env-1',
  name: 'region',
  value: 'ap-southeast-1',
  value_type: 'string',
  description: '',
}
const started: WorkflowStartedResponse = {
  task_id: 'task-1',
  workflow_run_id: 'run-1',
  event: 'workflow_started',
  data: { id: 'run-1', workflow_id: 'workflow-1', created_at: 1700000000 },
}
const nodeStarted: NodeStartedResponse = {
  ...started,
  event: 'node_started',
  data: createNodeTracing({ node_id: 'node-1', node_type: BlockEnum.Start }),
}
const nodeFinished: NodeFinishedResponse = {
  ...started,
  event: 'node_finished',
  data: { ...nodeStarted.data, status: NodeRunningStatus.Succeeded },
}
const finished: WorkflowFinishedResponse = {
  ...started,
  event: 'workflow_finished',
  data: {
    ...started.data,
    status: WorkflowRunningStatus.Succeeded,
    outputs: { answer: 'Result' },
    error: '',
    elapsed_time: 1,
    total_tokens: 10,
    total_steps: 1,
    created_by: { id: 'user-1', name: 'User', email: 'user@example.com' },
    finished_at: 1700000001,
  },
}

type TriggerResponse = Awaited<ReturnType<typeof api.triggerRun>>
// The generated client decodes a `text/event-stream` response into an async iterator of frames,
// which the contract's JSON output type does not describe.
const eventStream = (events: object[]) =>
  (async function* () {
    yield* events
  })() as TriggerResponse & AsyncGenerator<object>
const never = () => new Promise<never>(() => {})
const streamCallbacks = () => api.streamEvents.mock.lastCall?.[1]
const paused: WorkflowPausedResponse = {
  ...started,
  event: 'workflow_paused',
  data: { outputs: {}, paused_nodes: ['node-1'], reasons: [], workflow_run_id: 'run-1' },
}

const nodeTypes = { [CUSTOM_NODE]: CustomNode }

function Preview() {
  const open = useStore((s) => s.showDebugAndPreviewPanel)
  return open ? <WorkflowPreview /> : null
}

function createEditor({ preview = false, header = false, chatflow = false } = {}) {
  const mode = chatflow ? 'advanced-chat' : 'workflow'
  const node = createNode({
    id: 'node-1',
    width: 240,
    height: 100,
    data: { type: BlockEnum.Start, title: 'Start', variables: [], selected: true },
  })
  const queryClient = createConsoleQueryClient()
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    queryClient,
  })
  seedAppDetail(queryClient, createAppDetailFixture({ id: 'app-1', mode }))
  queryClient.setQueryData(consoleQuery.workspaces.current.triggers.get.queryKey({ input: {} }), [])
  queryClient.setQueryData(consoleQuery.workspaces.current.agentProviders.get.queryKey(), [])
  seedAppDslVersion(queryClient)
  seedModelProviderQueries(queryClient)
  seedToolProviders(queryClient, {
    builtInTools: [],
    customTools: [],
    workflowTools: [],
    mcpTools: [],
  })
  queryClient.setQueryData(consoleQuery.spec.schemaDefinitions.get.queryKey(), [])
  for (const endpoint of [
    consoleQuery.apps.byAppId.workflows.draft.environmentVariables.get,
    consoleQuery.apps.byAppId.workflows.draft.conversationVariables.get,
  ])
    queryClient.setQueryData(endpoint.queryKey({ input: { params: { app_id: 'app-1' } } }), {
      items: [],
    })
  const store = createTestWorkflowStore({
    isWorkflowDataLoaded: true,
    nodes: [node],
    showDebugAndPreviewPanel: preview || chatflow,
    environmentVariables: [environment],
  })
  const features = createFeaturesStore()
  const hooks = createHooksStore({})
  function Providers({ children }: { children: ReactNode }) {
    return (
      <ConsoleProvider>
        <navigation.NavigationProvider>
          <EditorResourceScope
            resource={{ kind: 'app', collaborationEnabled: false, appId: 'app-1', mode }}
          >
            <WorkflowContext value={store}>
              <FeaturesContext value={features}>
                <EventEmitterContextProvider>
                  <ReactFlowProvider>
                    <HooksStoreContext value={hooks}>
                      <div id="workflow-container" style={{ width: 960, height: 540 }}>
                        <ReactFlow defaultNodes={[node]} defaultEdges={[]} nodeTypes={nodeTypes} />
                        {children}
                        {header && (
                          <NuqsTestingAdapter>
                            <DatasetsDetailProvider nodes={[node]}>
                              <Header />
                            </DatasetsDetailProvider>
                          </NuqsTestingAdapter>
                        )}
                        {preview && <Preview />}
                      </div>
                    </HooksStoreContext>
                  </ReactFlowProvider>
                </EventEmitterContextProvider>
              </FeaturesContext>
            </WorkflowContext>
          </EditorResourceScope>
        </navigation.NavigationProvider>
      </ConsoleProvider>
    )
  }
  return { wrapper: Providers, store, features, hooks, node }
}

async function setup({ preview = false, header = false } = {}) {
  const { wrapper, store, features, hooks, node } = createEditor({ preview, header })
  const user = userEvent.setup()
  const closePreview = () =>
    user.click(screen.getByRole('button', { name: 'common.operation.close' }))
  const canvasUpdate = vi.fn<(message: EventEmitterValue) => void>()
  const view = await act(async () =>
    renderHook(
      () => {
        const flow = useReactFlow()
        const { eventEmitter } = useEventEmitterContextContext()
        eventEmitter?.useSubscription(canvasUpdate)
        return { run: useWorkflowRun(), flow }
      },
      { wrapper },
    ),
  )
  await waitFor(() => expect(view.result.current.flow.getNodes()).toHaveLength(1))
  act(() => hooks.getState().refreshAll(view.result.current.run))
  return { ...view, store, features, canvasUpdate, node, closePreview }
}

async function setupChatflow() {
  const { wrapper, store, hooks } = createEditor({ chatflow: true })
  const stopChat = vi.fn()
  const { result } = await act(async () =>
    renderHook(
      () => ({
        run: useWorkflowRun(),
        flow: useReactFlow(),
        chat: useChat({}, undefined, undefined, stopChat),
      }),
      { wrapper },
    ),
  )
  act(() => hooks.getState().refreshAll(result.current.run))
  return { result, store, stopChat }
}

beforeEach(() => {
  api.sync
    .mockReset()
    .mockResolvedValue({ result: 'success', hash: 'saved', updated_at: 1700000000 })
  api.runDetail.mockReset()
  api.executions.mockReset()
  api.streamEvents.mockClear()
  api.run.mockReset().mockImplementation(never)
  api.chatRun.mockReset().mockImplementation(never)
  api.triggerRun.mockReset()
  api.triggerRunAll.mockReset()
  api.events.mockReset().mockImplementation(never)
  api.stop.mockReset().mockResolvedValue({ result: 'success' })
  api.inspect.mockReset().mockResolvedValue([])
  api.track.mockReset()
  api.playAudio.mockReset()
  api.getAudioPlayer.mockReset().mockReturnValue({ playAudioWithAudio: api.playAudio })
})

afterEach(() => {
  vi.useRealTimers()
  act(() => toast.dismiss())
})

it('saves the graph before running and applies streamed results to the real workflow state', async () => {
  const pending = createDeferred<Awaited<ReturnType<typeof api.sync>>>()
  api.sync.mockReturnValueOnce(pending.promise)
  const { result, store } = await setup()
  let run: Promise<void>
  act(() => {
    run = result.current.run.handleRun({ inputs: { query: 'hello' } })
  })
  await waitFor(() => expect(api.sync).toHaveBeenCalledOnce())
  expect(api.streamEvents).not.toHaveBeenCalled()
  expect(api.sync).toHaveBeenCalledWith({
    params: { app_id: 'app-1' },
    body: expect.objectContaining({
      graph: expect.objectContaining({
        nodes: [
          expect.objectContaining({
            id: 'node-1',
            data: expect.objectContaining({ selected: false }),
          }),
        ],
      }),
    }),
  })
  await act(async () => {
    pending.resolve({ result: 'success', hash: 'saved', updated_at: 1700000000 })
    await run
  })
  expect(api.streamEvents).toHaveBeenCalledOnce()
  expect(api.run).toHaveBeenCalledExactlyOnceWith(
    { params: { app_id: 'app-1' }, body: { inputs: { query: 'hello' } } },
    { signal: expect.any(AbortSignal), context: { stream: true } },
  )
  const callbacks = streamCallbacks()
  assert(callbacks?.onWorkflowStarted && callbacks.onWorkflowFinished)
  act(() => callbacks.onWorkflowStarted?.(started))
  expect(store.getState().workflowRunningData).toMatchObject({
    task_id: 'task-1',
    result: { status: WorkflowRunningStatus.Running },
  })
  await act(async () => callbacks.onWorkflowFinished?.(finished))
  expect(store.getState().workflowRunningData).toMatchObject({
    result: { status: WorkflowRunningStatus.Succeeded, outputs: { answer: 'Result' } },
    resultText: 'Result',
  })
  expect(api.inspect).toHaveBeenCalledWith({
    kind: 'app',
    collaborationEnabled: false,
    appId: 'app-1',
    mode: 'workflow',
  })
})

it('ignores a late node result after leaving the editor without stopping the task', async () => {
  const pending = createDeferred<NodeFinishedResponse>()
  api.run.mockResolvedValueOnce(eventStream([started, nodeStarted, pending.promise]))
  using toastError = vi.spyOn(toast, 'error')
  const onCompleted = vi.fn()
  const { result, store, unmount } = await setup()
  await act(async () => result.current.run.handleRun({ inputs: {} }, { onCompleted }))
  await waitFor(() =>
    expect(result.current.flow.getNodes()[0]?.data._runningStatus).toBe(NodeRunningStatus.Running),
  )
  const running = store.getState().workflowRunningData
  unmount()
  await act(async () => pending.resolve(nodeFinished))

  expect(toastError).not.toHaveBeenCalled()
  expect(store.getState().workflowRunningData).toBe(running)
  expect(onCompleted).not.toHaveBeenCalled()
  expect(api.run.mock.lastCall?.[1]?.signal?.aborted).toBe(true)
  expect(api.stop).not.toHaveBeenCalled()
})

it.each([
  { before: [], late: started },
  { before: [started, nodeStarted], late: nodeFinished },
  { before: [started, nodeStarted, nodeFinished], late: finished },
])(
  'discards a late $late.event after closing Test Run without leaving the editor',
  async ({ before, late }) => {
    const pending = createDeferred<typeof late>()
    // A frame already buffered by the client can still arrive after abort.
    api.run.mockResolvedValueOnce(eventStream([...before, pending.promise]))
    using toastError = vi.spyOn(toast, 'error')
    const onCompleted = vi.fn()
    const { result, store, closePreview } = await setup({ preview: true })
    await act(async () => result.current.run.handleRun({ inputs: {} }, { onCompleted }))
    expect(store.getState().workflowRunningData?.result.status).toBe(WorkflowRunningStatus.Running)
    await closePreview()
    await act(async () => pending.resolve(late))

    expect(toastError).not.toHaveBeenCalled()
    expect(onCompleted).not.toHaveBeenCalled()
    expect(api.run.mock.lastCall?.[1]?.signal?.aborted).toBe(true)
    expect(store.getState().workflowRunningData).toBeUndefined()
    expect(result.current.flow.getNode('node-1')).toBeDefined()
    expect(api.stop).not.toHaveBeenCalled()
  },
)

it.each(['handleStop', 'handleRestart'] as const)(
  'ignores the interrupted Chatflow stream after %s',
  async (operation) => {
    api.chatRun.mockImplementationOnce(async (_input, options) => {
      const signal = options?.signal
      assert(signal)
      const pending = createDeferred<NodeFinishedResponse>()
      signal.addEventListener('abort', () => pending.reject(signal.reason), { once: true })
      return eventStream([
        started,
        nodeStarted,
        { event: 'message', task_id: started.task_id, id: 'answer', answer: 'Partial answer' },
        pending.promise,
      ])
    })
    const { result, store, stopChat } = await setupChatflow()
    const { flow } = result.current
    act(() => {
      flow.addNodes(createNode({ id: 'next', data: { type: BlockEnum.End, outputs: [] } }))
      flow.addEdges(createEdge({ source: 'node-1', target: 'next' }))
      result.current.chat.handleSend({ query: 'hello' }, {})
    })
    await waitFor(() => expect(result.current.chat.chatList.at(-1)?.content).toBe('Partial answer'))
    expect(flow.getNode('node-1')?.data._runningStatus).toBe(NodeRunningStatus.Running)
    expect(flow.getEdges()[0]?.data._waitingRun).toBe(true)

    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    await act(async () => result.current.chat[operation]())

    // Restart retires immediately. Stop waits for the server's terminal event.
    expect(api.chatRun.mock.lastCall?.[1]?.signal?.aborted).toBe(operation === 'handleRestart')
    if (operation === 'handleStop') {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(5000)
      })
    }
    expect(stopChat).toHaveBeenCalledExactlyOnceWith(started.task_id)
    expect(api.chatRun.mock.lastCall?.[1]?.signal?.aborted).toBe(true)
    const stoppedAnswer = {
      content: 'Partial answer',
      workflowProcess: {
        status: WorkflowRunningStatus.StopUnconfirmed,
        tracing: [{ status: NodeRunningStatus.StopUnconfirmed }],
      },
    }
    expect(result.current.chat.chatList).toMatchObject(
      operation === 'handleRestart' ? [] : [{ content: 'hello' }, stoppedAnswer],
    )
    expect(store.getState().workflowRunningData?.result.status).toBe(
      WorkflowRunningStatus.StopUnconfirmed,
    )
    expect(store.getState().showVariableInspectPanel).toBe(false)
    expect(flow.getNode('node-1')?.data._runningStatus).toBe(
      operation === 'handleStop' ? NodeRunningStatus.StopUnconfirmed : undefined,
    )
    expect(flow.getNode('next')?.data._waitingRun).toBe(false)
    expect(flow.getEdges()[0]?.data._waitingRun).toBe(false)
    expect(api.track).not.toHaveBeenCalledWith('workflow_run_failed', expect.anything())
  },
)

it('clears running markers when switching from a regenerated reply to a paused sibling', async () => {
  const form = createHumanInputFormFixture()
  const pending = createDeferred<NodeFinishedResponse>()
  const retry = { task_id: 'task-2', workflow_run_id: 'run-2', message_id: 'retry' }
  api.chatRun
    .mockResolvedValueOnce(
      eventStream([
        { ...started, message_id: 'original' },
        { ...started, event: 'human_input_required', data: form },
        { ...paused, data: { ...paused.data, paused_nodes: [form.node_id] } },
      ]),
    )
    .mockResolvedValueOnce(
      eventStream([
        { ...started, ...retry, data: { ...started.data, id: retry.workflow_run_id } },
        { ...nodeStarted, ...retry },
        pending.promise,
      ]),
    )
  const { result, stopChat } = await setupChatflow()
  const { flow } = result.current
  act(() => {
    flow.addNodes(
      createNode({
        id: form.node_id,
        data: { ...humanInput.defaultValue, type: BlockEnum.HumanInput },
      }),
    )
    flow.addEdges(createEdge({ source: 'node-1', target: form.node_id }))
    result.current.chat.handleSend({ query: 'hello' }, {})
  })
  await waitFor(() => expect(result.current.chat.isResponding).toBe(false))
  act(() => {
    result.current.chat.handleSend({ query: 'hello' }, {})
  })
  await waitFor(() =>
    expect(flow.getNode('node-1')?.data._runningStatus).toBe(NodeRunningStatus.Running),
  )
  expect(flow.getEdges()[0]?.data._waitingRun).toBe(true)

  act(() => result.current.chat.handleSwitchSibling('original', {}))
  await act(async () => pending.resolve({ ...nodeFinished, ...retry }))
  expect(result.current.chat.chatList.at(-1)).toMatchObject({
    id: 'original',
    workflowProcess: { status: WorkflowRunningStatus.Paused },
    humanInputFormDataList: [form],
  })
  expect(api.chatRun.mock.lastCall?.[1]?.signal?.aborted).toBe(true)
  expect(api.events.mock.lastCall?.[0].params.workflow_run_id).toBe(started.workflow_run_id)
  expect(api.events.mock.lastCall?.[1]?.signal?.aborted).toBe(false)
  expect(stopChat).not.toHaveBeenCalled()
  expect(flow.getNode('node-1')?.data._runningStatus).toBeUndefined()
  expect(flow.getEdges()[0]?.data._waitingRun).toBe(false)
  expect(result.current.chat.isResponding).toBe(false)

  act(() => result.current.chat.handleSwitchSibling('retry', {}))
  expect(result.current.chat.chatList.at(-1)?.workflowProcess).toMatchObject({
    status: WorkflowRunningStatus.Stopped,
    tracing: [{ status: NodeRunningStatus.Stopped }],
  })
})

it.each(['handleStop', 'handleRestart'] as const)(
  'does not start a cancelled Chatflow response or stop the previous task on %s during draft sync',
  async (operation) => {
    api.chatRun.mockResolvedValueOnce(eventStream([started, finished]))
    const { result, stopChat } = await setupChatflow()
    act(() => {
      result.current.chat.handleSend({ query: 'hello' }, {})
    })
    await waitFor(() => expect(result.current.chat.isResponding).toBe(false))
    expect(api.chatRun).toHaveBeenCalledOnce()

    const sync = createDeferred<Awaited<ReturnType<typeof api.sync>>>()
    api.sync.mockReturnValueOnce(sync.promise)
    act(() => {
      result.current.chat.handleSend({ query: 'next' }, {})
    })
    await waitFor(() => expect(api.sync).toHaveBeenCalledTimes(2))
    await act(async () => {
      result.current.chat[operation]()
      sync.resolve({ result: 'success', hash: 'saved', updated_at: 1700000000 })
    })
    expect(api.chatRun).toHaveBeenCalledOnce()
    expect(stopChat).not.toHaveBeenCalled()
  },
)

it('returns from run history without restoring an active node on the draft', async () => {
  const user = userEvent.setup()
  const pending = createDeferred<NodeFinishedResponse>()
  api.run.mockResolvedValueOnce(eventStream([started, nodeStarted, pending.promise]))
  const { result, store, canvasUpdate } = await setup({ preview: true, header: true })
  await act(async () => result.current.run.handleRun({ inputs: {} }))
  await waitFor(() =>
    expect(result.current.flow.getNode('node-1')?.data._runningStatus).toBe(
      NodeRunningStatus.Running,
    ),
  )
  await user.click(screen.getByRole('button', { name: 'workflow.common.viewRunHistory' }))
  await user.click(await screen.findByRole('button', { name: /^Test Run \(/ }))
  await user.click(await screen.findByRole('button', { name: 'workflow.common.goBackToEdit' }))
  await act(async () => pending.resolve(nodeFinished))

  expect(store.getState().historyWorkflowData).toBeUndefined()
  expect(api.run.mock.lastCall?.[1]?.signal?.aborted).toBe(true)
  expect(api.stop).not.toHaveBeenCalled()
  expect(canvasUpdate.mock.lastCall?.[0]).toMatchObject({
    type: WORKFLOW_DATA_UPDATE,
    payload: { nodes: [{ id: 'node-1', data: { _runningStatus: undefined, _waitingRun: false } }] },
  })
})

it('detaches the run before backing up the canvas for version history', async () => {
  const user = userEvent.setup()
  const pending = createDeferred<NodeFinishedResponse>()
  api.run.mockResolvedValueOnce(eventStream([started, nodeStarted, pending.promise]))
  using toastError = vi.spyOn(toast, 'error')
  const { result, store } = await setup({ preview: true, header: true })
  await act(async () => result.current.run.handleRun({ inputs: {} }))
  await waitFor(() =>
    expect(result.current.flow.getNode('node-1')?.data._runningStatus).toBe(
      NodeRunningStatus.Running,
    ),
  )
  await user.click(screen.getByRole('button', { name: 'workflow.common.versionHistory' }))
  act(() => result.current.flow.setNodes([createNode({ id: 'older-node' })]))
  await act(async () => pending.resolve(nodeFinished))

  expect(toastError).not.toHaveBeenCalled()
  expect(api.run.mock.lastCall?.[1]?.signal?.aborted).toBe(true)
  expect(api.stop).not.toHaveBeenCalled()
  expect(store.getState().workflowRunningData).toBeUndefined()
  const draft = store.getState().backupDraft
  expect(draft?.nodes[0]?.id).toBe('node-1')
  expect(draft?.nodes[0]?.data._runningStatus).toBeUndefined()
})

it('keeps the new result when a previous run reports its task ID after reopening Test Run', async () => {
  const previous = createDeferred<WorkflowStartedResponse>()
  api.run
    .mockResolvedValueOnce(eventStream([previous.promise]))
    .mockResolvedValueOnce(eventStream([started, finished]))
  const { result, store, closePreview } = await setup({ preview: true })
  await act(async () => result.current.run.handleRun({ inputs: {} }))
  await closePreview()
  await act(async () => {
    store.getState().setShowDebugAndPreviewPanel(true)
    await result.current.run.handleRun({ inputs: {} })
  })
  await act(async () => previous.resolve({ ...started, task_id: 'previous-task' }))
  expect(store.getState().workflowRunningData).toMatchObject({
    task_id: started.task_id,
    result: { status: WorkflowRunningStatus.Succeeded, outputs: finished.data.outputs },
  })
})

it.each(['editor', 'preview'])(
  'skips the run when the %s closes while saving the draft',
  async (target) => {
    const pending = createDeferred<Awaited<ReturnType<typeof api.sync>>>()
    api.sync.mockReturnValueOnce(pending.promise)
    const { result, unmount, closePreview } = await setup({ preview: target === 'preview' })
    let run: Promise<void>
    act(() => {
      run = result.current.run.handleRun({ inputs: {} })
    })
    await waitFor(() => expect(api.sync).toHaveBeenCalledOnce())
    if (target === 'editor') unmount()
    else await closePreview()
    await act(async () => {
      pending.resolve({ result: 'success', hash: 'saved', updated_at: 1700000000 })
      await run
    })
    expect(api.run).not.toHaveBeenCalled()
  },
)

it('leaves the active run alone when a new caller has already been cancelled', async () => {
  const { result } = await setup()
  await act(async () => result.current.run.handleRun({ inputs: {} }))
  await act(async () => result.current.run.handleRun({}, { ownerSignal: AbortSignal.abort() }))
  expect(api.sync).toHaveBeenCalledOnce()
  expect(api.run).toHaveBeenCalledOnce()
  expect(api.run.mock.lastCall?.[1]?.signal?.aborted).toBe(false)
})

it.each([
  { owner: 'editor', status: WorkflowRunningStatus.Running },
  { owner: 'caller', status: WorkflowRunningStatus.Stopped },
  { owner: 'preview', status: undefined },
])('stops waiting for a webhook when the $owner leaves', async ({ owner, status }) => {
  const caller = new AbortController()
  const pending = createDeferred<TriggerResponse>()
  const response = eventStream([started])
  const close = vi.spyOn(response, 'return')
  api.triggerRun.mockReturnValueOnce(pending.promise)
  const { result, store, unmount, closePreview } = await setup({ preview: owner === 'preview' })
  let run: Promise<void>
  act(() => {
    run = result.current.run.handleRun(
      {},
      { ownerSignal: caller.signal },
      { mode: TriggerType.Webhook, webhookNodeId: 'node-1' },
    )
  })
  await waitFor(() => expect(api.triggerRun).toHaveBeenCalledOnce())
  if (owner === 'editor') unmount()
  else if (owner === 'preview') await closePreview()
  else act(() => caller.abort())
  await act(async () => {
    pending.resolve(response)
    await run
  })
  expect(api.triggerRun.mock.lastCall?.[1]?.signal?.aborted).toBe(true)
  expect(close).toHaveBeenCalledOnce()
  expect(api.streamEvents).not.toHaveBeenCalled()
  expect(api.stop).not.toHaveBeenCalled()
  expect(store.getState().isListening).toBe(owner === 'editor')
  expect(store.getState().workflowRunningData?.result.status).toBe(status)
})

it('keeps a new webhook listener independent of a paused run and cancels retries on exit', async () => {
  const caller = new AbortController()
  const resumed = createDeferred<Awaited<ReturnType<typeof api.events>>>()
  api.run.mockResolvedValueOnce(eventStream([started, paused]))
  api.events.mockReturnValueOnce(resumed.promise)
  api.triggerRun
    .mockResolvedValueOnce({ status: 'waiting', retry_in: 2000 })
    .mockResolvedValueOnce({ status: 'failed', message: 'Unexpected retry' })
  using toastError = vi.spyOn(toast, 'error')
  const onError = vi.fn()
  const { result, store, unmount } = await setup()
  await act(async () => result.current.run.handleRun({}, { ownerSignal: caller.signal, onError }))
  await waitFor(() => expect(api.events).toHaveBeenCalledOnce())

  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  let run: Promise<void>
  await act(async () => {
    run = result.current.run.handleRun({}, undefined, {
      mode: TriggerType.Webhook,
      webhookNodeId: 'node-1',
    })
  })
  expect(api.triggerRun).toHaveBeenCalledOnce()
  expect(api.events.mock.lastCall?.[1]?.signal?.aborted).toBe(true)
  await act(async () => resumed.reject(new DOMException('Aborted', 'AbortError')))
  expect(onError).not.toHaveBeenCalled()
  act(() => caller.abort())
  expect(store.getState()).toMatchObject({
    isListening: true,
    workflowRunningData: { result: { status: WorkflowRunningStatus.Running } },
  })

  unmount()
  await act(async () => {
    await vi.advanceTimersByTimeAsync(2000)
    await run
  })
  expect(api.triggerRun).toHaveBeenCalledOnce()
  expect(toastError).not.toHaveBeenCalled()
  expect(api.stop).not.toHaveBeenCalled()
})

it('detaches the resumed stream even after the original trigger stream has ended', async () => {
  api.triggerRun.mockResolvedValueOnce(eventStream([started, paused]))
  const pending = createDeferred<Awaited<ReturnType<typeof api.events>>>()
  api.events.mockReturnValueOnce(pending.promise)
  const onError = vi.fn()
  const { result, unmount } = await setup()
  await act(async () =>
    result.current.run.handleRun(
      {},
      { onError },
      { mode: TriggerType.Webhook, webhookNodeId: 'node-1' },
    ),
  )
  await waitFor(() => expect(api.events).toHaveBeenCalledOnce())
  unmount()
  await act(async () => pending.reject(new DOMException('Aborted', 'AbortError')))
  expect(onError).not.toHaveBeenCalled()
  expect(api.events.mock.lastCall?.[1]?.signal?.aborted).toBe(true)
  expect(api.stop).not.toHaveBeenCalled()
})

it.each([
  ['无法连接到服务器。', 'connection_failed', 'connection_failed'],
  ['AbortError: Aborted', 'stream_read_error', 'AbortError: Aborted'],
  ['Invalid input', 'invalid_param', 'Invalid input'],
])('reports the failure "%s" (%s) to analytics as "%s"', async (message, code, reason) => {
  const { result, store } = await setup()
  await act(async () => result.current.run.handleRun({ inputs: {} }))
  const callbacks = streamCallbacks()
  assert(callbacks?.onWorkflowStarted && callbacks.onError)
  act(() => {
    callbacks.onWorkflowStarted?.(started)
    callbacks.onError?.(message, code)
  })

  expect(store.getState().workflowRunningData?.result.error).toBe(message)
  expect(api.track.mock.lastCall?.[1]).toMatchObject({ reason })
})

it('marks the active node failed and reports the current trace in bounded analytics chunks', async () => {
  const { result, store } = await setup()
  await act(async () => result.current.run.handleRun({ inputs: {} }))
  const callbacks = streamCallbacks()
  assert(callbacks?.onWorkflowStarted && callbacks.onNodeStarted && callbacks.onError)
  const trace = createNodeTracing({ node_id: 'node-1', inputs: { query: '🙂'.repeat(1100) } })
  act(() => {
    callbacks.onWorkflowStarted?.(started)
    callbacks.onNodeStarted?.({ ...started, event: 'node_started', data: trace })
    callbacks.onError?.('Server Error')
  })
  const data = store.getState().workflowRunningData
  expect(data).toMatchObject({
    result: { status: WorkflowRunningStatus.Failed, error: 'Server Error' },
    tracing: [expect.objectContaining({ status: NodeRunningStatus.Failed })],
  })
  expect(result.current.flow.getNode('node-1')?.data._runningStatus).toBe(NodeRunningStatus.Failed)
  const event = api.track.mock.lastCall?.[1]
  expect(event).toMatchObject({
    workflow_id: 'app-1',
    reason: 'Server Error',
    data: { workflow_status: WorkflowRunningStatus.Failed, workflow_tracing_count: 1 },
  })
  const eventData = event?.data
  assert(eventData && typeof eventData === 'object' && 'workflow_data_chunks' in eventData)
  const chunks = eventData.workflow_data_chunks
  assert(
    Array.isArray(chunks) && chunks.every((chunk): chunk is string => typeof chunk === 'string'),
  )
  expect(chunks.length).toBeGreaterThan(1)
  expect(chunks.every((chunk) => Array.from(chunk).length <= 900)).toBe(true)
  expect(chunks.join('')).toBe(JSON.stringify(data))
})

it.each([
  {
    mode: TriggerType.Schedule,
    options: { scheduleNodeId: 'schedule-1' },
    body: { node_id: 'schedule-1' },
    url: 'run',
  },
  {
    mode: TriggerType.Webhook,
    options: { webhookNodeId: 'webhook-1' },
    body: { node_id: 'webhook-1' },
    url: 'run',
  },
  {
    mode: TriggerType.Plugin,
    options: { pluginNodeId: 'plugin-1' },
    body: { node_id: 'plugin-1' },
    url: 'run',
  },
  {
    mode: TriggerType.All,
    options: { allNodeIds: ['trigger-1', 'trigger-2'] },
    body: { node_ids: ['trigger-1', 'trigger-2'] },
    url: 'run-all',
  },
])(
  'listens for $mode triggers and aborts the pending request when stopped',
  async ({ mode, options, body, url }) => {
    const pending = createDeferred<TriggerResponse>()
    const trigger = url === 'run-all' ? api.triggerRunAll : api.triggerRun
    trigger.mockReturnValueOnce(pending.promise)
    const { result, store } = await setup()
    let run: Promise<void>
    act(() => {
      run = result.current.run.handleRun({}, undefined, { mode, ...options })
    })
    await waitFor(() => expect(trigger).toHaveBeenCalledOnce())
    expect(trigger).toHaveBeenCalledWith(
      { params: { app_id: 'app-1' }, body },
      { signal: expect.any(AbortSignal), context: { stream: true } },
    )
    expect(api.triggerRun.mock.calls.length + api.triggerRunAll.mock.calls.length).toBe(1)
    expect(store.getState().isListening).toBe(true)
    const signal = trigger.mock.lastCall?.[1]?.signal
    assert(signal instanceof AbortSignal)
    act(() => result.current.run.handleStopRun(''))
    expect(signal.aborted).toBe(true)
    expect(store.getState()).toMatchObject({
      isListening: false,
      workflowRunningData: { result: { status: WorkflowRunningStatus.Stopped } },
    })
    await act(async () => {
      pending.resolve({})
      await run
    })
  },
)

it('keeps streamed text and stops an Agent trace and canvas without child calls or node_finished', async () => {
  const { result, store } = await setup()
  await act(async () => result.current.run.handleRun({ inputs: {} }))
  const callbacks = streamCallbacks()
  assert(callbacks?.onWorkflowStarted && callbacks.onNodeStarted && callbacks.onTextChunk)
  act(() => {
    callbacks.onWorkflowStarted?.(started)
    callbacks.onNodeStarted?.({
      ...started,
      event: 'node_started',
      data: createNodeTracing({ node_id: 'node-1', node_type: BlockEnum.AgentV2 }),
    })
    callbacks.onTextChunk?.({ ...started, event: 'text_chunk', data: { text: 'Partial' } })
    result.current.run.handleStopRun('task-1')
  })
  await waitFor(() =>
    expect(api.stop).toHaveBeenCalledExactlyOnceWith({
      params: { app_id: 'app-1', task_id: 'task-1' },
    }),
  )
  expect(store.getState().workflowRunningData).toMatchObject({
    result: { id: 'run-1', status: 'running' },
    resultText: 'Partial',
    tracing: [{ node_id: 'node-1' }],
  })
  await act(async () =>
    callbacks.onWorkflowFinished?.({
      ...finished,
      data: {
        ...finished.data,
        status: 'stopped',
        outputs: { answer: '' },
        error: 'User requested stop',
      },
    }),
  )
  expect(store.getState().workflowRunningData).toMatchObject({
    result: { id: 'run-1', status: 'stopped' },
    resultText: 'Partial',
    tracing: [{ node_id: 'node-1', status: 'stopped' }],
  })
  expect(result.current.flow.getNode('node-1')?.data._runningStatus).toBe('stopped')
  expect(store.getState().showVariableInspectPanel).toBe(true)
})

it.each([
  { backendStatus: 'running', expected: 'stop_unconfirmed' },
  { backendStatus: 'stopped', expected: 'stopped' },
  { backendStatus: 'failed', expected: 'failed' },
  { backendStatus: 'succeeded', expected: 'succeeded' },
  { backendStatus: 'partial-succeeded', expected: 'succeeded' },
])(
  'checks the run when a stop has no terminal frame and the server reports $backendStatus',
  async ({ backendStatus, expected }) => {
    const { result, store } = await setup()
    api.runDetail.mockResolvedValue({
      id: 'run-1',
      status: backendStatus,
      inputs: {},
      outputs: {},
      graph: {},
    })
    await act(async () => result.current.run.handleRun({ inputs: {} }))
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    const callbacks = streamCallbacks()
    assert(callbacks?.onWorkflowStarted && callbacks.onNodeStarted)
    await act(async () => {
      callbacks.onWorkflowStarted?.(started)
      callbacks.onNodeStarted?.({
        ...started,
        event: 'node_started',
        data: createNodeTracing({ node_id: 'node-1', node_type: BlockEnum.AgentV2 }),
      })
      result.current.run.handleStopRun('task-1')
      await vi.advanceTimersByTimeAsync(1500)
    })
    expect(store.getState().workflowRunningData).toMatchObject({
      result: {
        id: 'run-1',
        status: backendStatus === 'partial-succeeded' ? backendStatus : expected,
      },
      tracing: [{ node_id: 'node-1', status: expected }],
    })
    expect(result.current.flow.getNode('node-1')?.data._runningStatus).toBe(expected)
  },
)

it('keeps a running workflow stoppable after the request fails', async () => {
  const { result, store } = await setup()
  api.stop.mockRejectedValueOnce(new Error('Offline'))
  await act(async () => result.current.run.handleRun({ inputs: {} }))
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  await act(async () => {
    streamCallbacks()?.onWorkflowStarted?.(started)
    result.current.run.handleStopRun('task-1')
    await vi.advanceTimersByTimeAsync(1500)
  })
  expect(store.getState().workflowRunningData?.result.status).toBe('running')
  expect(api.runDetail).not.toHaveBeenCalled()
  api.runDetail.mockResolvedValue({
    id: 'run-1',
    status: 'stopped',
    inputs: {},
    outputs: {},
    graph: {},
  })
  await act(async () => {
    result.current.run.handleStopRun('task-1')
    await vi.advanceTimersByTimeAsync(1500)
  })
  expect(api.stop).toHaveBeenCalledTimes(2)
  expect(store.getState().workflowRunningData?.result.status).toBe('stopped')
})

const pausedRun = { id: 'run-1', status: 'paused', inputs: {}, outputs: {}, graph: {} }
const externalPause: WorkflowPausedResponse = {
  ...paused,
  data: { ...paused.data, reasons: [{ TYPE: 'external_wait', node_id: 'node-1' }] },
}
function mockExternalWait() {
  api.runDetail.mockResolvedValue(pausedRun)
  api.executions.mockResolvedValue({
    data: [{ id: 'execution-1', node_id: 'node-1', node_type: 'agent', status: 'paused' }],
  })
}

it.each(['before', 'after'])(
  'keeps a failed Chatflow stop retryable during an external wait %s the first poll returns',
  async (timing) => {
    const { result, store, stopChat } = await setupChatflow()
    api.chatRun.mockResolvedValueOnce(
      eventStream([
        { ...started, message_id: 'reply' },
        {
          ...nodeStarted,
          data: { ...nodeStarted.data, id: 'execution-1', node_type: BlockEnum.Agent },
        },
        externalPause,
      ]),
    )
    mockExternalWait()
    const firstPoll = createDeferred<Awaited<ReturnType<typeof api.runDetail>>>()
    if (timing === 'before') api.runDetail.mockReturnValueOnce(firstPoll.promise)
    const answer = () => result.current.chat.chatList.at(-1)?.workflowProcess
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] })
    await act(async () => {
      result.current.chat.handleSend({ query: 'hello' }, {})
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(answer()).toMatchObject({
      status: 'paused',
      tracing: [{ node_id: 'node-1', status: timing === 'before' ? 'running' : 'paused' }],
    })
    stopChat
      .mockRejectedValueOnce(new Error('Offline'))
      .mockResolvedValueOnce({ result: 'success' })
    await act(async () => result.current.chat.handleStop())
    expect(stopChat).toHaveBeenCalledExactlyOnceWith(started.task_id)
    expect(result.current.chat.isResponding).toBe(true)
    expect(answer()?.status).toBe('paused')
    expect(store.getState().workflowRunningData?.result.status).toBe('paused')

    api.runDetail.mockResolvedValue({ ...pausedRun, status: 'stopped' })
    await act(async () => result.current.chat.handleStop())
    expect(stopChat).toHaveBeenCalledTimes(2)
    expect(stopChat).toHaveBeenLastCalledWith(started.task_id)
    await act(async () => {
      if (timing === 'before') firstPoll.resolve(pausedRun)
      await vi.advanceTimersByTimeAsync(1500)
    })
    expect(api.runDetail).toHaveBeenCalledTimes(2)
    expect(store.getState().workflowRunningData?.result.status).toBe('stopped')
    expect(result.current.flow.getNode('node-1')?.data._runningStatus).toBe('stopped')
    expect(answer()).toMatchObject({
      status: 'stopped',
      pauseReasons: undefined,
      tracing: [{ node_id: 'node-1', status: 'stopped' }],
    })
    expect(result.current.chat.isResponding).toBe(false)
  },
)

async function startExternalWait() {
  const { result, store } = await setup()
  const onCompleted = vi.fn()
  const onSnapshot = vi.fn()
  mockExternalWait()
  await act(async () =>
    result.current.run.handleRun(
      { inputs: {} },
      { onCompleted, onExternalWorkflowSnapshot: onSnapshot },
    ),
  )
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] })
  await act(async () => {
    streamCallbacks()?.onWorkflowStarted?.(started)
    streamCallbacks()?.onWorkflowPaused?.(externalPause)
    await vi.advanceTimersByTimeAsync(0)
  })
  expect(store.getState().workflowRunningData?.result).toMatchObject({
    status: 'paused',
    external_wait: true,
  })
  return { result, store, onSnapshot, onCompleted }
}

it('refreshes a paused external wait on a stop receipt and settles from its snapshot', async () => {
  const { result, store, onSnapshot, onCompleted } = await startExternalWait()
  api.runDetail.mockResolvedValue({ ...pausedRun, status: 'stopped' })
  await act(async () => {
    result.current.run.handleStopRun('task-1')
    await vi.advanceTimersByTimeAsync(0)
  })
  expect(store.getState().workflowRunningData).toMatchObject({
    result: { status: 'stopped', external_wait: false },
    tracing: [{ node_id: 'node-1', status: 'stopped' }],
  })
  expect(result.current.flow.getNode('node-1')?.data._runningStatus).toBe('stopped')
  expect(result.current.flow.getNode('node-1')?.data._waitingRun).toBe(false)
  await act(async () => vi.advanceTimersByTimeAsync(3000))
  expect(api.runDetail).toHaveBeenCalledTimes(2)
  expect(onSnapshot.mock.calls.map(([run]) => run.status)).toEqual(['paused', 'stopped'])
  expect(onSnapshot.mock.invocationCallOrder.at(-1)).toBeLessThan(
    onCompleted.mock.invocationCallOrder[0]!,
  )
  expect(onCompleted).toHaveBeenCalledOnce()
})

it('preserves the real output when an external wait succeeds between the last poll and Stop', async () => {
  const { result, store, onSnapshot, onCompleted } = await startExternalWait()
  api.runDetail.mockResolvedValue({
    ...pausedRun,
    status: 'succeeded',
    outputs: { answer: 'Already finished' },
  })
  api.executions.mockResolvedValue({
    data: [{ id: 'execution-1', node_id: 'node-1', node_type: 'agent', status: 'succeeded' }],
  })
  await act(async () => {
    result.current.run.handleStopRun('task-1')
    await vi.advanceTimersByTimeAsync(0)
  })
  expect(store.getState().workflowRunningData).toMatchObject({
    result: { status: 'succeeded' },
    resultText: 'Already finished',
  })
  expect(onSnapshot.mock.calls.map(([run]) => run.status)).toEqual(['paused', 'succeeded'])
  expect(onCompleted).toHaveBeenCalledExactlyOnceWith(false, undefined)
})

it('keeps polling when the stop receipt arrives before the external run has finished', async () => {
  const { result, store, onCompleted } = await startExternalWait()
  api.runDetail
    .mockResolvedValueOnce({ ...pausedRun, status: 'running' })
    .mockResolvedValue({ ...pausedRun, status: 'stopped' })
  await act(async () => {
    result.current.run.handleStopRun('task-1')
    await vi.advanceTimersByTimeAsync(0)
  })
  expect(store.getState().workflowRunningData?.result.status).toBe('running')
  expect(onCompleted).not.toHaveBeenCalled()
  await act(async () => vi.advanceTimersByTimeAsync(1500))
  expect(store.getState().workflowRunningData?.result.status).toBe('stopped')
  expect(onCompleted).toHaveBeenCalledOnce()
})

it('keeps the external poller when the run resumes before the stop receipt', async () => {
  const { result, store, onSnapshot, onCompleted } = await startExternalWait()
  const receipt = createDeferred<Awaited<ReturnType<typeof api.stop>>>()
  api.stop.mockReturnValueOnce(receipt.promise)
  api.runDetail.mockResolvedValue({ ...pausedRun, status: 'running' })
  await act(async () => {
    result.current.run.handleStopRun('task-1')
    await vi.advanceTimersByTimeAsync(1500)
  })
  expect(store.getState().workflowRunningData?.result.status).toBe('running')
  await act(async () => {
    receipt.resolve({ result: 'success' })
    await vi.advanceTimersByTimeAsync(1500)
  })
  expect(store.getState().workflowRunningData?.result.status).toBe('running')
  expect(onCompleted).not.toHaveBeenCalled()

  api.runDetail.mockResolvedValue({
    ...pausedRun,
    status: 'succeeded',
    outputs: { answer: 'Done' },
  })
  await act(async () => vi.advanceTimersByTimeAsync(1500))
  expect(store.getState().workflowRunningData).toMatchObject({
    result: { status: 'succeeded' },
    resultText: 'Done',
  })
  expect(onSnapshot.mock.calls.at(-1)?.[0].status).toBe('succeeded')
  expect(onCompleted).toHaveBeenCalledOnce()
})

it('does not publish a second terminal snapshot when polling finishes before a stop receipt', async () => {
  const { result, onSnapshot, onCompleted } = await startExternalWait()
  const receipt = createDeferred<Awaited<ReturnType<typeof api.stop>>>()
  api.stop.mockReturnValueOnce(receipt.promise)
  api.runDetail.mockResolvedValue({
    id: 'run-1',
    status: 'stopped',
    inputs: {},
    outputs: {},
    graph: {},
  })
  await act(async () => {
    result.current.run.handleStopRun('task-1')
    await vi.advanceTimersByTimeAsync(1500)
  })
  expect(onSnapshot.mock.calls.map(([run]) => run.status)).toEqual(['paused', 'stopped'])
  await act(async () => receipt.resolve({ result: 'success' }))
  expect(onSnapshot).toHaveBeenCalledTimes(2)
  expect(onCompleted).toHaveBeenCalledOnce()
})

it('ignores an external stop receipt after switching runs even if the task ID is reused', async () => {
  const { result, store, onSnapshot, onCompleted } = await startExternalWait()
  const receipt = createDeferred<Awaited<ReturnType<typeof api.stop>>>()
  api.stop.mockReturnValueOnce(receipt.promise)
  await act(async () => result.current.run.handleStopRun('task-1'))
  const nextSnapshot = vi.fn()
  const nextCompleted = vi.fn()
  await act(async () => {
    await result.current.run.handleRun(
      { inputs: {} },
      { onExternalWorkflowSnapshot: nextSnapshot, onCompleted: nextCompleted },
    )
    streamCallbacks()?.onWorkflowStarted?.({
      ...started,
      task_id: started.task_id,
      workflow_run_id: 'run-2',
      data: { ...started.data, id: 'run-2' },
    })
  })
  await act(async () => {
    receipt.resolve({ result: 'success' })
    await vi.advanceTimersByTimeAsync(1500)
  })
  expect(onSnapshot).toHaveBeenCalledOnce()
  expect(onCompleted).not.toHaveBeenCalled()
  expect(nextSnapshot).not.toHaveBeenCalled()
  expect(nextCompleted).not.toHaveBeenCalled()
  expect(store.getState().workflowRunningData?.result).toMatchObject({
    id: 'run-2',
    status: 'running',
  })
})

it('ignores an old stop readback once a new run replaces the stream', async () => {
  const { result, store } = await setup()
  const pending = createDeferred<Awaited<ReturnType<typeof api.runDetail>>>()
  api.runDetail.mockReturnValueOnce(pending.promise)
  await act(async () => result.current.run.handleRun({ inputs: {} }))
  const signal = api.run.mock.lastCall?.[1]?.signal
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  await act(async () => {
    streamCallbacks()?.onWorkflowStarted?.(started)
    result.current.run.handleStopRun('task-1')
    await vi.advanceTimersByTimeAsync(1500)
  })
  expect(api.runDetail).toHaveBeenCalledOnce()
  await act(async () => result.current.run.handleRun({ inputs: {} }))
  expect(signal?.aborted).toBe(true)
  await act(async () => {
    streamCallbacks()?.onWorkflowStarted?.({
      ...started,
      task_id: 'task-2',
      workflow_run_id: 'run-2',
      data: { ...started.data, id: 'run-2' },
    })
    pending.resolve({ id: 'run-1', status: 'stopped', inputs: {}, outputs: {}, graph: {} })
  })
  expect(store.getState().workflowRunningData?.result).toMatchObject({
    id: 'run-2',
    status: 'running',
  })
})

it('keeps the first draft backup while inspecting another graph and restores its canvas and environment', async () => {
  const { result, store, features, canvasUpdate, node } = await setup()
  const originalFeatures = features.getState().features
  await act(async () => result.current.run.handleBackupDraft())
  await waitFor(() => expect(api.sync).toHaveBeenCalledOnce())
  await act(async () => {
    result.current.flow.setNodes([createNode({ id: 'history-node' })])
    store.getState().setEnvironmentVariables([])
    features.getState().setFeatures({ opening: { enabled: true, opening_statement: 'Published' } })
  })
  await act(async () => result.current.run.handleBackupDraft())
  expect(api.sync).toHaveBeenCalledOnce()
  act(() => result.current.run.handleLoadBackupDraft())
  expect(canvasUpdate).toHaveBeenCalledWith({
    type: WORKFLOW_DATA_UPDATE,
    payload: expect.objectContaining({ nodes: [expect.objectContaining({ id: node.id })] }),
  })
  expect(store.getState().environmentVariables).toEqual([environment])
  expect(features.getState().features).toEqual(originalFeatures)
})

it.each([
  { params: { token: 'public-token' }, url: '/text-to-audio', isPublic: true },
  { params: { appId: 'app-2' }, url: '/apps/app-2/text-to-audio', isPublic: false },
])(
  'creates the $url audio player only when streamed audio arrives',
  async ({ params, url, isPublic }) => {
    const pending = createDeferred<TriggerResponse>()
    api.triggerRun.mockReturnValueOnce(pending.promise)
    const { result } = await setup()
    let run: Promise<void>
    act(() => {
      run = result.current.run.handleRun(params, undefined, {
        mode: TriggerType.Webhook,
        webhookNodeId: 'node-1',
      })
    })
    await waitFor(() => expect(api.triggerRun).toHaveBeenCalledOnce())
    expect(api.getAudioPlayer).not.toHaveBeenCalled()
    const stream = eventStream([
      { ...started },
      { event: 'tts_message', message_id: 'message-1', audio: 'YXVkaW8=', audio_type: 'audio/wav' },
      { event: 'tts_message', message_id: 'message-1', audio: 'bW9yZQ==', audio_type: 'audio/wav' },
    ])
    await act(async () => {
      pending.resolve(stream)
      await run
    })
    await waitFor(() => expect(api.playAudio).toHaveBeenCalledTimes(2))
    expect(api.getAudioPlayer).toHaveBeenCalledExactlyOnceWith(
      url,
      isPublic,
      expect.any(String),
      'none',
      'none',
      expect.any(Function),
    )
    expect(api.playAudio).toHaveBeenLastCalledWith('bW9yZQ==', true, 'audio/wav')
  },
)

it('does not start a preview stopped while the draft is being saved', async () => {
  const pending = createDeferred<Awaited<ReturnType<typeof api.sync>>>()
  api.sync.mockReturnValueOnce(pending.promise)
  const { result } = await setup()
  const controller = new AbortController()
  let run: Promise<void>
  act(() => {
    run = result.current.run.handleRun({ inputs: {} }, { ownerSignal: controller.signal })
  })
  await waitFor(() => expect(api.sync).toHaveBeenCalledOnce())
  controller.abort()
  await act(async () => {
    pending.resolve({ result: 'success', hash: 'saved', updated_at: 1700000000 })
    await run
  })
  expect(api.streamEvents).not.toHaveBeenCalled()
  expect(api.stop).not.toHaveBeenCalled()
})

it('aborts the run transport when stopped before a task identifier arrives', async () => {
  const { result, store } = await setup()
  await act(async () => result.current.run.handleRun({ inputs: {} }))
  act(() => result.current.run.handleStopRun(''))
  expect(api.run.mock.lastCall?.[1]?.signal?.aborted).toBe(true)
  expect(api.stop).not.toHaveBeenCalled()
  expect(store.getState().workflowRunningData?.result.status).toBe(WorkflowRunningStatus.Stopped)
})

it.each([
  { name: 'published variables', variables: [{ ...environment, value: 'eu-west-1' }] },
  { name: 'no published variables', variables: [] },
])(
  'restores a published graph and replaces the draft environment with $name',
  async ({ variables }) => {
    const { result, store, features, canvasUpdate } = await setup()
    const published = createWorkflowResponseFixture({
      id: 'published-1',
      version: '2026-10-18T00:00:00Z',
      hash: 'published-hash',
      created_at: 1700000000,
      updated_at: 1700000001,
      created_by: finished.data.created_by,
      updated_by: finished.data.created_by,
      marked_name: 'Release',
      marked_comment: '',
      tool_published: false,
      graph: {
        nodes: [
          createNode({
            id: 'published-node',
            selected: true,
            data: { type: BlockEnum.Start, title: 'Published', variables: [], selected: true },
          }),
        ],
        edges: [],
        viewport: { x: 10, y: 20, zoom: 0.8 },
      },
      features: {
        opening_statement: 'Welcome',
        suggested_questions: ['Help'],
        suggested_questions_after_answer: { enabled: true },
        text_to_speech: { enabled: false },
        speech_to_text: { enabled: false },
        retriever_resource: { enabled: true },
        sensitive_word_avoidance: { enabled: false },
        file_upload: features.getState().features.file,
      },
      environment_variables: variables,
    })
    // The saved version carries no upload config; restoring keeps the server's current limits.
    const uploadConfig = createFileUploadConfigFixture({ file_size_limit: 50 })
    store.getState().setFileUploadConfig(uploadConfig)
    act(() => result.current.run.handleRestoreFromPublishedWorkflow(published))
    expect(canvasUpdate).toHaveBeenCalledWith({
      type: WORKFLOW_DATA_UPDATE,
      payload: {
        nodes: [
          expect.objectContaining({
            id: 'published-node',
            selected: false,
            data: expect.objectContaining({ selected: false }),
          }),
        ],
        edges: [],
      },
    })
    expect(store.getState().environmentVariables).toEqual(variables)
    expect(features.getState().features).toMatchObject({
      opening: { enabled: true, opening_statement: 'Welcome', suggested_questions: ['Help'] },
      suggested: { enabled: true },
    })
    expect(features.getState().features.file?.fileUploadConfig).toEqual(uploadConfig)
  },
)

it.each([false, true])(
  'resumes a paused run once and applies completion (trigger: %s)',
  async (trigger) => {
    const { result, store } = await setup()
    const onFinished = vi.fn()
    if (trigger) api.triggerRun.mockResolvedValueOnce(eventStream([started, paused, paused]))
    await act(async () =>
      result.current.run.handleRun(
        { inputs: {} },
        { onWorkflowFinished: onFinished },
        trigger ? { mode: TriggerType.Webhook, webhookNodeId: 'node-1' } : undefined,
      ),
    )
    if (!trigger) {
      const callbacks = streamCallbacks()
      assert(callbacks?.onWorkflowStarted && callbacks.onWorkflowPaused)
      act(() => {
        callbacks.onWorkflowStarted?.(started)
        callbacks.onWorkflowPaused?.(paused)
        callbacks.onWorkflowPaused?.(paused)
      })
    }
    await waitFor(() => expect(api.events).toHaveBeenCalledOnce())
    expect(api.events).toHaveBeenCalledWith(
      {
        params: { workflow_run_id: 'run-1' },
        query: { include_state_snapshot: 'true', continue_on_pause: 'true' },
      },
      { signal: expect.any(AbortSignal), context: { stream: true } },
    )
    expect(store.getState().workflowRunningData?.result.status).toBe(WorkflowRunningStatus.Paused)
    const resumed = streamCallbacks()
    assert(resumed?.onWorkflowStarted && resumed.onWorkflowFinished)
    act(() => resumed.onWorkflowStarted?.(started))
    expect(store.getState().workflowRunningData?.result.status).toBe(WorkflowRunningStatus.Running)
    await act(async () => resumed.onWorkflowFinished?.(finished))
    expect(store.getState().workflowRunningData).toMatchObject({
      task_id: 'task-1',
      result: { status: WorkflowRunningStatus.Succeeded },
      resultText: 'Result',
    })
    expect(onFinished).toHaveBeenCalledExactlyOnceWith(finished)
  },
)

it.each([
  { status: 'succeeded' as const, expectedResultText: 'Remote finished' },
  { status: 'failed' as const, expectedResultText: '' },
  { status: 'stopped' as const, expectedResultText: '' },
])(
  'reports an external wait ending as $status through reads without starting another run',
  async ({ status, expectedResultText }) => {
    const { result, store } = await setup()
    const onSnapshot = vi.fn()
    const onCompleted = vi.fn()
    const error = status === 'succeeded' ? undefined : 'Remote agent did not complete'
    api.runDetail
      .mockResolvedValueOnce({ id: 'run-1', status: 'paused', inputs: {}, outputs: {}, graph: {} })
      .mockResolvedValue({
        id: 'run-1',
        status,
        inputs: {},
        outputs: status === 'succeeded' ? { result: 'Remote finished' } : null,
        error,
        graph: {},
      })
    api.executions
      .mockResolvedValueOnce({
        data: [{ id: 'execution-1', node_id: 'node-1', node_type: 'agent', status: 'paused' }],
      })
      .mockResolvedValue({
        data: [
          {
            id: 'execution-1',
            node_id: 'node-1',
            node_type: 'agent',
            status: status === 'stopped' ? 'failed' : 'succeeded',
            error: status === 'stopped' ? 'User requested stop' : null,
            process_data: { external_invocation_id: 'invocation-1' },
          },
        ],
      })
    await act(async () =>
      result.current.run.handleRun(
        { inputs: {} },
        { onExternalWorkflowSnapshot: onSnapshot, onCompleted },
      ),
    )
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] })
    const callbacks = streamCallbacks()
    assert(callbacks?.onWorkflowStarted && callbacks.onWorkflowPaused)
    await act(async () => {
      callbacks.onWorkflowStarted?.(started)
      callbacks.onWorkflowPaused?.({
        ...paused,
        data: { ...paused.data, reasons: [{ TYPE: 'external_wait', node_id: 'node-1' }] },
      })
      void callbacks.onCompleted?.(false)
    })
    expect(store.getState().workflowRunningData?.result).toMatchObject({
      status: 'paused',
      external_wait: true,
      human_input_wait: false,
    })
    expect(onCompleted).not.toHaveBeenCalled()
    expect(api.events).not.toHaveBeenCalled()
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1500)
    })
    expect(store.getState().workflowRunningData?.result.status).toBe(status)
    expect(store.getState().workflowRunningData?.resultText).toBe(expectedResultText)
    const nodeStatus = status === 'stopped' ? 'stopped' : 'succeeded'
    expect(store.getState().workflowRunningData?.tracing?.[0]?.status).toBe(nodeStatus)
    expect(result.current.flow.getNode('node-1')?.data._runningStatus).not.toBe('failed')
    expect(onSnapshot).toHaveBeenCalledTimes(2)
    expect(onCompleted).toHaveBeenCalledExactlyOnceWith(status !== 'succeeded', error)
    expect(api.run).toHaveBeenCalledOnce()
    expect(api.events).not.toHaveBeenCalled()
  },
)

it('honors the trigger retry interval before consuming the eventual run stream', async () => {
  const { result, store } = await setup()
  api.triggerRun
    .mockResolvedValueOnce({ status: 'waiting', retry_in: 2000 })
    .mockResolvedValueOnce(eventStream([started, finished]))
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  let run: Promise<void>
  await act(async () => {
    run = result.current.run.handleRun({}, undefined, {
      mode: TriggerType.Schedule,
      scheduleNodeId: 'node-1',
    })
  })
  expect(api.triggerRun).toHaveBeenCalledOnce()
  expect(store.getState().isListening).toBe(true)
  await act(async () => vi.advanceTimersByTimeAsync(1999))
  expect(api.triggerRun).toHaveBeenCalledOnce()
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1)
    await run
  })
  expect(api.triggerRun).toHaveBeenCalledTimes(2)
  expect(store.getState()).toMatchObject({
    isListening: false,
    workflowRunningData: { result: { status: WorkflowRunningStatus.Succeeded } },
  })
})

it.each([
  { failure: 'server', message: 'Trigger unavailable' },
  { failure: 'network', message: 'Network failed' },
])(
  'leaves listening mode when a trigger request fails at the $failure boundary',
  async ({ failure, message }) => {
    const { result, store } = await setup()
    if (failure === 'server') api.triggerRun.mockResolvedValueOnce({ status: 'failed', message })
    else api.triggerRun.mockRejectedValueOnce(new Error(message))
    await act(async () =>
      result.current.run.handleRun({}, undefined, {
        mode: TriggerType.Webhook,
        webhookNodeId: 'node-1',
      }),
    )
    expect(store.getState()).toMatchObject({
      isListening: false,
      workflowRunningData: { result: { status: WorkflowRunningStatus.Failed, error: message } },
    })
  },
)

it('aborts handleRun and opens the checklist when a node becomes invalid during draft save', async () => {
  const pending = createDeferred<Awaited<ReturnType<typeof api.sync>>>()
  api.sync.mockReturnValueOnce(pending.promise)
  const onCompleted = vi.fn()
  const { result, store } = await setup()
  act(() => {
    store.setState({ showDebugAndPreviewPanel: true, showInputsPanel: false })
  })

  let run: Promise<void>
  act(() => {
    run = result.current.run.handleRun({ inputs: { query: 'hello' } }, { onCompleted })
  })
  await waitFor(() => expect(api.sync).toHaveBeenCalledOnce())
  expect(api.run).not.toHaveBeenCalled()

  act(() => {
    store.setState({
      checklistItems: [
        {
          id: 'llm-1',
          type: BlockEnum.LLM,
          title: 'LLM',
          errorMessages: ['Model is required'],
          canNavigate: true,
        },
      ],
    })
  })

  await act(async () => {
    pending.resolve({ result: 'success', hash: 'saved', updated_at: 1700000000 })
    await run
  })

  expect(api.run).not.toHaveBeenCalled()
  expect(api.streamEvents).not.toHaveBeenCalled()
  expect(onCompleted).toHaveBeenCalledExactlyOnceWith(true)
  expect(store.getState()).toMatchObject({
    checklistOpen: true,
    showDebugAndPreviewPanel: false,
    workflowRunningData: undefined,
  })
})

it('does not save or start handleRun when the checklist already has errors', async () => {
  const onCompleted = vi.fn()
  const { result, store } = await setup()
  act(() => {
    store.setState({
      showDebugAndPreviewPanel: true,
      showInputsPanel: true,
      checklistItems: [
        {
          id: 'tool-1',
          type: BlockEnum.Tool,
          title: 'Weekday',
          errorMessages: ['Month is required'],
          canNavigate: true,
        },
      ],
    })
  })

  await act(async () => result.current.run.handleRun({ inputs: {} }, { onCompleted }))

  expect(api.sync).not.toHaveBeenCalled()
  expect(api.run).not.toHaveBeenCalled()
  expect(onCompleted).toHaveBeenCalledExactlyOnceWith(true)
  expect(store.getState()).toMatchObject({
    checklistOpen: true,
    showDebugAndPreviewPanel: true,
    workflowRunningData: undefined,
  })
})
