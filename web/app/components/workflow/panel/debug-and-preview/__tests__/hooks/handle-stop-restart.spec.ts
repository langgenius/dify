import type { useWorkflowRun } from '@/app/components/workflow/hooks/use-workflow-run'
import type { StreamRequest } from '@/service/event-stream'
import { ORPCError } from '@orpc/client'
import { act } from '@testing-library/react'
import { createNodeTracing } from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowFlowHook as renderHook } from '@/app/components/workflow/__tests__/workflow-test-env'
import { useWorkflowInteractions } from '@/app/components/workflow/hooks/use-workflow-panel-interactions'
import { BlockEnum } from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { streamEvents } from '@/service/event-stream'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { createHumanInputFormFixture } from '@/test/fixtures/workflow-process'
import { useChat } from '../../hooks'

type Callbacks = NonNullable<Parameters<ReturnType<typeof useWorkflowRun>['handleRun']>[1]>
const mocks = vi.hoisted(() => ({ run: vi.fn(), inspect: vi.fn(), events: vi.fn<StreamRequest>() }))
const getCallStatuses = vi.hoisted(() =>
  vi.fn<
    typeof import('@/service/console').consoleClient.apps.byAppId.workflowRuns.byWorkflowRunId.agentCallStatuses.get
  >(),
)
// boundary: the status endpoint can confirm a child after both SSE subscriptions have ended.
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'apps.byAppId.workflowRuns.byWorkflowRunId.agentCallStatuses.get': getCallStatuses,
    }),
  }
})
// Control only the transport. Both streams use the production dispatch and completion logic.
vi.mock('@/service/workflow-events', () => ({
  workflowRunEventsRequest: () => mocks.events,
}))
beforeEach(() => {
  vi.resetAllMocks()
  getCallStatuses.mockResolvedValue({ workflow_run_id: 'first', items: [], next_call_id: null })
  mocks.events.mockResolvedValue(createDeferred().promise)
})
afterEach(() => {
  vi.useRealTimers()
})

const hooksStoreProps = {
  handleRun: mocks.run,
  fetchInspectVars: mocks.inspect,
}

it.each(['preview', 'editor'])(
  'detaches a pending sibling stream when the %s closes',
  async (target) => {
    const pending = createDeferred<{ event: string }>()
    mocks.events.mockReturnValueOnce(pending.promise)
    using toastError = vi.spyOn(toast, 'error')
    const sibling = {
      id: 'answer-1',
      isAnswer: true,
      content: '',
      workflow_run_id: 'paused-run',
      humanInputFormDataList: [createHumanInputFormFixture()],
    }
    const { result, unmount } = renderHook(
      () => ({ ...useChat({}, undefined, [sibling]), ...useWorkflowInteractions() }),
      {
        resource: { kind: 'app', appId: 'app-1', mode: 'advanced-chat' },
        initialStoreState: { showDebugAndPreviewPanel: true },
        hooksStoreProps,
      },
    )
    act(() => result.current.handleSwitchSibling(sibling.id, {}))
    expect(mocks.events).toHaveBeenCalledOnce()
    if (target === 'preview') act(() => result.current.handleCancelDebugAndPreviewPanel())
    else unmount()

    await act(async () => {
      if (target === 'preview') pending.resolve({ event: 'ping' })
      else pending.reject(new Error('Late resume error'))
    })
    expect(mocks.events.mock.lastCall?.[0].signal.aborted).toBe(true)
    expect(mocks.inspect).not.toHaveBeenCalled()
    expect(toastError).not.toHaveBeenCalled()
  },
)

it.each(['handleStop', 'handleRestart'] as const)(
  '%s aborts an active run, stops its server task and resets iteration counters',
  (operation) => {
    let signal: AbortSignal | undefined
    const stopChat = vi.fn()
    mocks.run.mockImplementation((_params: unknown, callbacks: Callbacks) => {
      signal = callbacks.ownerSignal
      callbacks.onData!('answer', true, {
        conversationId: 'conversation',
        messageId: 'message',
        taskId: 'task-active',
      })
    })
    const { result, store } = renderHook(() => useChat({}, undefined, undefined, stopChat), {
      initialStoreState: { iterTimes: 4, loopTimes: 8 },
      hooksStoreProps,
    })
    act(() => {
      result.current.handleSend({ query: 'test' }, {})
    })
    expect(result.current.isResponding).toBe(true)
    act(() => {
      result.current[operation]()
    })
    expect(signal?.aborted).toBe(true)
    expect(stopChat).toHaveBeenCalledExactlyOnceWith('task-active')
    expect(result.current.isResponding).toBe(false)
    expect(store.getState()).toMatchObject({ iterTimes: 1, loopTimes: 1 })
  },
)

it('does not send an empty task id when stopped before any run', () => {
  const stopChat = vi.fn()
  const { result } = renderHook(() => useChat({}, undefined, undefined, stopChat), {
    hooksStoreProps,
  })
  act(() => {
    result.current.handleStop()
  })
  expect(stopChat).not.toHaveBeenCalled()
})

const startConversationRun = () => {
  mocks.run.mockImplementation((_params: unknown, callbacks: Callbacks) => {
    callbacks.onData!('answer', true, {
      conversationId: 'conversation-1',
      messageId: 'message-1',
      taskId: 'task-1',
    })
  })
}

it('retires the editor debug workspaces on restart after a conversation', () => {
  const retireDebugWorkspaces = vi.fn()
  startConversationRun()
  const { result } = renderHook(
    () => useChat({}, undefined, undefined, undefined, retireDebugWorkspaces),
    { hooksStoreProps },
  )
  act(() => {
    result.current.handleSend({ query: 'test' }, {})
  })
  act(() => {
    result.current.handleRestart()
  })
  expect(retireDebugWorkspaces).toHaveBeenCalledOnce()
})

it('retires the editor debug workspaces on restart even before any conversation in this mount', () => {
  const retireDebugWorkspaces = vi.fn()
  const { result } = renderHook(
    () => useChat({}, undefined, undefined, undefined, retireDebugWorkspaces),
    { hooksStoreProps },
  )
  act(() => {
    result.current.handleRestart()
  })
  expect(retireDebugWorkspaces).toHaveBeenCalledOnce()
})

it('retires the editor debug workspaces once on unmount after a conversation', () => {
  const retireDebugWorkspaces = vi.fn()
  startConversationRun()
  const { result, unmount } = renderHook(
    () => useChat({}, undefined, undefined, undefined, retireDebugWorkspaces),
    { hooksStoreProps },
  )
  act(() => {
    result.current.handleSend({ query: 'test' }, {})
  })
  unmount()
  expect(retireDebugWorkspaces).toHaveBeenCalledOnce()
})

// After a page refresh the panel no longer knows the earlier Conversation id,
// yet closing it must still retire the sandbox that conversation left behind.
it('retires the editor debug workspaces on unmount without a conversation in this mount', () => {
  const retireDebugWorkspaces = vi.fn()
  const { unmount } = renderHook(
    () => useChat({}, undefined, undefined, undefined, retireDebugWorkspaces),
    { hooksStoreProps },
  )
  expect(retireDebugWorkspaces).not.toHaveBeenCalled()
  unmount()
  expect(retireDebugWorkspaces).toHaveBeenCalledOnce()
})

it('cancels suggested questions on stop and removes loaded suggestions on restart', async () => {
  let callbacks: Callbacks
  mocks.run.mockImplementation((_params: unknown, value: Callbacks) => {
    callbacks = value
  })
  const cancel = vi.fn()
  const getSuggested = vi.fn((_id: string, onCancel: (cancel: () => void) => void) => {
    onCancel(cancel)
    return Promise.resolve({ data: ['Follow up'] })
  })
  const { result } = renderHook(
    () => useChat({ suggested_questions_after_answer: { enabled: true } }),
    { hooksStoreProps },
  )
  act(() => {
    result.current.handleSend({ query: 'test' }, { onGetSuggestedQuestions: getSuggested })
  })
  await act(async () => {
    await callbacks.onCompleted!(false)
  })
  expect(result.current.suggestedQuestions).toEqual(['Follow up'])
  act(() => {
    result.current.handleStop()
  })
  expect(cancel).toHaveBeenCalledOnce()
  act(() => {
    result.current.handleRestart()
  })
  expect(result.current.suggestedQuestions).toEqual([])
  expect(result.current.isResponding).toBe(false)
})

function renderPreview(stopChat: (taskId: string) => Promise<unknown>) {
  const { queryClient } = createConsoleQueryWrapper()
  const lastRunKey = consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.get.queryKey({
    input: { params: { app_id: 'app-1', node_id: 'agent' } },
  })
  queryClient.setQueryData(lastRunKey, { id: 'previous' })
  const hook = renderHook(() => useChat({}, undefined, undefined, stopChat), {
    resource: { kind: 'app', appId: 'app-1', mode: 'advanced-chat' },
    queryClient,
    hooksStoreProps,
  })
  function send(id: string) {
    act(() => {
      hook.result.current.handleSend({ query: id }, {})
    })
    const callbacks = mocks.run.mock.lastCall![1] as Callbacks
    const signal = callbacks.ownerSignal!
    const start = () => {
      act(() => {
        callbacks.onWorkflowStarted!({
          event: 'workflow_started',
          workflow_run_id: id,
          task_id: `task-${id}`,
          message_id: id,
          data: { id, workflow_id: 'flow', created_at: 1 },
        })
        callbacks.onData!('Partial', true, { messageId: id })
      })
    }
    return { signal, callbacks, start }
  }
  return { ...hook, send, queryClient, lastRunKey }
}

it('keeps preview streaming after a rejected stop and allows a retry for the same task', async () => {
  vi.useFakeTimers()
  const pending = createDeferred()
  const stop = vi.fn().mockReturnValueOnce(pending.promise).mockResolvedValue({ result: 'success' })
  const { result, send } = renderPreview(stop)
  const { start, signal, callbacks } = send('first')
  start()
  act(() => {
    result.current.handleStop()
    result.current.handleStop()
    callbacks.onData!(' answer', false, { messageId: 'first' })
  })
  expect(stop).toHaveBeenCalledExactlyOnceWith('task-first')
  await act(async () => {
    pending.reject(new Error('Stop rejected'))
    await vi.advanceTimersByTimeAsync(6000)
  })
  expect(result.current.isResponding).toBe(true)
  expect(mocks.events).not.toHaveBeenCalled()
  expect(signal.aborted).toBe(false)
  act(() => callbacks.onData!(' continues', false, { messageId: 'first' }))
  expect(result.current.chatList.at(-1)).toMatchObject({
    content: 'Partial answer continues',
    workflowProcess: { status: 'running' },
  })
  await act(async () => result.current.handleStop())
  expect(stop).toHaveBeenNthCalledWith(2, 'task-first')
  expect(result.current.isResponding).toBe(false)
  await act(async () => {
    await vi.advanceTimersByTimeAsync(5000)
  })
  expect(signal.aborted).toBe(true)
  expect(result.current.chatList.at(-1)?.workflowProcess?.status).toBe('stop_unconfirmed')
})

it('ignores a late stop receipt after preview restart and leaves the new task active', async () => {
  vi.useFakeTimers()
  const pending = createDeferred()
  const stop = vi.fn(() => pending.promise)
  const { result, send } = renderPreview(stop)
  const first = send('first')
  first.start()
  act(() => {
    result.current.handleStop()
    result.current.handleRestart()
  })
  expect(first.signal.aborted).toBe(true)
  expect(stop).toHaveBeenCalledOnce()
  const second = send('second')
  second.start()
  await act(async () => {
    pending.resolve()
    await vi.advanceTimersByTimeAsync(6000)
  })
  expect(second.signal.aborted).toBe(false)
  expect(result.current.isResponding).toBe(true)
  expect(result.current.chatList.at(-1)).toMatchObject({
    id: 'second',
    workflowProcess: { status: 'running' },
  })
  expect(mocks.events).not.toHaveBeenCalled()
})

it('cancels locally before the first preview event without sending an empty task id', () => {
  const stop = vi.fn()
  const { result, send } = renderPreview(stop)
  const { signal } = send('first')
  act(() => {
    result.current.handleStop()
  })
  expect(stop).not.toHaveBeenCalled()
  expect(signal.aborted).toBe(true)
  expect(result.current.isResponding).toBe(false)
  expect(result.current.chatList.at(-1)?.isError).toBeFalsy()
})

function stopped(id: string) {
  return {
    event: 'workflow_finished',
    task_id: id,
    workflow_run_id: id,
    data: {
      id,
      workflow_id: 'flow',
      status: 'stopped',
      outputs: {},
      error: 'User requested stop',
      elapsed_time: 1,
      total_tokens: 10,
      total_steps: 1,
      created_at: 1,
      created_by: { id: 'user', name: 'User', email: 'user@example.com' },
      finished_at: 2,
    },
  }
}

function callFrame(callId: string, status: string, executionId = 'attempt') {
  return {
    event: 'agent_log',
    task_id: 'task-first',
    data: {
      id: callId,
      node_id: 'agent',
      node_execution_id: executionId,
      label: 'Agent Call',
      metadata: { type: 'agent_call' },
      status,
      data: {
        call_id: callId,
        target_kind: callId === 'delivery' ? 'dify' : 'temporary',
        target_id: 'target',
        created_at: '2026-12-14T01:00:00Z',
        status,
        status_details: {
          lifecycle_status: status,
          ...(status === 'stopped' && { stop_confirmed_at: '2026-12-14T01:00:03Z' }),
        },
        reply_state: status === 'running' ? 'pending' : 'no_reply',
        ...(status === 'stopped' && { status_message: 'Stopped because the parent run ended.' }),
      },
    },
  }
}

// A terminal frame always ends its own stream. Only the other stream can still have
// earlier child events in flight.
function terminalFrames(id: string) {
  const tail = createDeferred<unknown[]>()
  async function* frames() {
    yield* await tail.promise
  }
  const end = async (events: unknown[]) => {
    await act(async () => {
      tail.resolve(events)
      await vi.advanceTimersByTimeAsync(0)
    })
  }
  return {
    frames,
    close: (...events: unknown[]) => end([...events, stopped(id)]),
    disconnect: () => end([]),
  }
}

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms)
  })
}

async function stopPreview(...children: ReturnType<typeof callFrame>[]) {
  vi.useFakeTimers()
  const preview = renderPreview(vi.fn().mockResolvedValue({ result: 'success' }))
  const { result, store, queryClient, lastRunKey } = preview
  const original = terminalFrames('first')
  const replay = terminalFrames('first')
  mocks.events.mockResolvedValueOnce(replay.frames())
  async function* liveFrames() {
    yield {
      event: 'workflow_started',
      workflow_run_id: 'first',
      task_id: 'task-first',
      message_id: 'first',
      data: { id: 'first', workflow_id: 'flow', created_at: 1 },
    }
    yield { event: 'message', task_id: 'task-first', id: 'first', answer: 'Partial' }
    if (children.length) {
      yield {
        task_id: 'task-first',
        workflow_run_id: 'first',
        event: 'node_started',
        data: createNodeTracing({ id: 'attempt', node_id: 'agent', node_type: BlockEnum.Agent }),
      }
      yield* children
    }
    yield* original.frames()
  }
  const request = vi.fn<StreamRequest>().mockResolvedValue(liveFrames())
  const completed = vi.fn()
  mocks.run.mockImplementationOnce((_params: unknown, callbacks: Callbacks) => {
    streamEvents(request, {
      ...callbacks,
      onCompleted: (...args) => {
        completed(...args)
        return callbacks.onCompleted!(...args)
      },
    })
  })
  act(() => {
    result.current.handleSend({ query: 'first' }, {})
  })
  await advance(0)
  act(() => store.getState().setMessageLogItem(result.current.chatList.at(-1)))
  await act(async () => result.current.handleStop())
  const process = () => result.current.chatList.at(-1)?.workflowProcess
  const calls = () => process()?.tracing[0]?.subagentCalls
  const signal = request.mock.calls[0]![0].signal
  const isInvalidated = () => queryClient.getQueryState(lastRunKey)?.isInvalidated
  return { ...preview, original, replay, signal, completed, process, calls, isInvalidated }
}

it.each([
  { scenario: 'no children', children: [] },
  { scenario: 'a confirmed child', children: [callFrame('delivery', 'stopped')] },
])(
  'lets the original terminal frame complete and refresh once with $scenario',
  async ({ children }) => {
    const { original, signal, completed, isInvalidated, process } = await stopPreview(...children)
    expect(isInvalidated()).toBe(false)
    await original.close()
    await advance(6000)
    expect(process()?.status).toBe('stopped')
    expect(completed).toHaveBeenCalledExactlyOnceWith()
    expect(signal.aborted).toBe(false)
    expect(getCallStatuses).not.toHaveBeenCalled()
    expect(mocks.events).not.toHaveBeenCalled()
    expect(mocks.inspect).toHaveBeenCalledExactlyOnceWith({})
    expect(isInvalidated()).toBe(true)
  },
)

it('updates the preview and open log after the parent ends without another call frame', async () => {
  const confirmedAt = '2026-12-14T01:00:06Z'
  const { original, calls, process, store } = await stopPreview(
    callFrame('delivery', 'succeeded'),
    callFrame('temporary', 'running'),
  )
  await original.close()
  await advance(5000)
  expect(process()?.status).toBe('stopped')
  expect(calls()?.map((call) => call.status)).toEqual(['succeeded', 'running'])
  expect(getCallStatuses.mock.calls[0]?.[0]).toEqual({
    params: { app_id: 'app-1', workflow_run_id: 'first' },
    query: { limit: 100 },
  })

  getCallStatuses.mockResolvedValue({
    workflow_run_id: 'first',
    next_call_id: null,
    items: [
      {
        call_id: 'temporary',
        node_id: 'agent',
        node_execution_id: 'stored-attempt',
        graph_node_execution_id: 'attempt',
        status: 'stopped',
        stop_requested_at: '2026-12-14T01:00:00Z',
        stop_confirmed_at: confirmedAt,
        terminal_at: confirmedAt,
      },
    ],
  })
  await advance(1000)
  expect(calls()).toMatchObject([
    { call_id: 'delivery', status: 'succeeded' },
    {
      call_id: 'temporary',
      status: 'stopped',
      status_details: { lifecycle_status: 'stopped', stop_confirmed_at: confirmedAt },
    },
  ])
  expect(store.getState().messageLogItem).toMatchObject({ workflowProcess: process() })
  const polls = getCallStatuses.mock.calls.length
  await advance(3000)
  expect(getCallStatuses).toHaveBeenCalledTimes(polls)
})

it('starts each poll from page one and keeps checking earlier calls after a transient failure', async () => {
  const empty = { workflow_run_id: 'first', next_call_id: null, items: [] }
  const confirmed = {
    call_id: 'delivery',
    node_id: 'agent',
    node_execution_id: 'attempt',
    graph_node_execution_id: null,
    status: 'stopped' as const,
    stop_requested_at: '2026-12-14T01:00:00Z',
    stop_confirmed_at: '2026-12-14T01:00:03Z',
    terminal_at: '2026-12-14T01:00:03Z',
  }
  getCallStatuses
    .mockResolvedValueOnce({
      ...empty,
      items: [{ ...confirmed, stop_confirmed_at: null }],
      next_call_id: 'delivery',
    })
    .mockResolvedValueOnce({
      ...empty,
      items: [{ ...confirmed, call_id: 'temporary', status: 'failed' }],
    })
    .mockRejectedValueOnce(new ORPCError('SERVER_ERROR', { status: 503 }))
    .mockResolvedValueOnce({ ...empty, items: [confirmed] })
  const { calls, original } = await stopPreview(
    callFrame('delivery', 'running'),
    callFrame('temporary', 'queued'),
  )
  await original.close()
  expect(calls()?.map((call) => call.status)).toEqual(['running', 'failed'])
  await advance(2000)
  expect(getCallStatuses.mock.calls.map(([input]) => input.query?.after_call_id)).toEqual([
    undefined,
    'delivery',
    undefined,
    undefined,
  ])
  expect(calls()?.map((call) => call.status)).toEqual(['stopped', 'failed'])
})

it.each([400, 401, 403, 404])('stops preview checks after an HTTP %i response', async (status) => {
  getCallStatuses.mockRejectedValue(new ORPCError('REQUEST_ERROR', { status }))
  const { calls, original } = await stopPreview(callFrame('temporary', 'stop_unconfirmed'))
  await original.close()
  await advance(20000)
  expect(getCallStatuses).toHaveBeenCalledOnce()
  expect(calls()?.[0]?.status).toBe('stop_unconfirmed')
})

it('bounds checks for missing calls and preserves unknown outcomes', async () => {
  const { calls, original } = await stopPreview(
    callFrame('delivery', 'outcome_unknown'),
    callFrame('temporary', 'stop_unconfirmed'),
  )
  await original.close()
  await advance(30000)
  expect(getCallStatuses).toHaveBeenCalledTimes(15)
  expect(calls()?.map((call) => call.status)).toEqual(['outcome_unknown', 'stop_unconfirmed'])
})

it('leaves calls unconfirmed when the only stream closes with just the parent result', async () => {
  const { original, signal, process, calls, completed } = await stopPreview(
    callFrame('delivery', 'running'),
    callFrame('temporary', 'queued'),
  )
  await original.close()
  await advance(6000)
  expect(process()?.status).toBe('stopped')
  expect(calls()?.map((call) => call.status)).toEqual(['running', 'queued'])
  expect(completed).toHaveBeenCalledOnce()
  expect(mocks.events).not.toHaveBeenCalled()
  expect(signal.aborted).toBe(false)
  expect(mocks.inspect).toHaveBeenCalledOnce()
})

it('uses a parent-only replay after the original closes without a terminal frame', async () => {
  const { original, replay, process, calls, completed, signal } = await stopPreview(
    callFrame('delivery', 'running'),
    callFrame('temporary', 'queued'),
  )
  await original.disconnect()
  expect(completed).toHaveBeenCalledOnce()
  expect(process()?.status).toBe('stop_unconfirmed')
  await advance(1500)
  await replay.close()
  expect(process()?.status).toBe('stopped')
  expect(calls()?.map((call) => call.status)).toEqual(['running', 'queued'])
  await advance(6000)
  expect(mocks.events).toHaveBeenCalledOnce()
  expect(mocks.events.mock.calls[0]![0].signal.aborted).toBe(false)
  expect(signal.aborted).toBe(false)
  expect(mocks.inspect).toHaveBeenCalledOnce()
})

it('accepts child results before the original terminal frame when replay closes first', async () => {
  const {
    original,
    replay,
    calls,
    process,
    store,
    signal,
    completed,
    isInvalidated,
    queryClient,
    lastRunKey,
  } = await stopPreview(callFrame('delivery', 'running'), callFrame('temporary', 'queued'))
  await advance(1500)
  await replay.close()
  expect(process()?.status).toBe('stopped')
  expect(calls()?.map((call) => call.status)).toEqual(['running', 'queued'])
  expect(isInvalidated()).toBe(true)
  queryClient.setQueryData(lastRunKey, { id: 'refetched' })
  await original.close(callFrame('delivery', 'stopped'), callFrame('temporary', 'not_executed'))
  expect(calls()).toMatchObject([
    {
      call_id: 'delivery',
      status: 'stopped',
      status_message: 'Stopped because the parent run ended.',
    },
    { call_id: 'temporary', status: 'not_executed' },
  ])
  expect(signal.aborted).toBe(false)
  expect(completed).toHaveBeenCalledOnce()
  expect(mocks.inspect).toHaveBeenCalledOnce()
  expect(isInvalidated()).toBe(false)
  expect(store.getState().messageLogItem).toMatchObject({ workflowProcess: process() })
})

it('keeps an in-flight replay for matching call snapshots until its own terminal frame', async () => {
  const { original, replay, calls, process, store, signal } = await stopPreview(
    callFrame('delivery', 'running'),
    callFrame('temporary', 'queued'),
  )
  await advance(1500)
  await original.close(callFrame('delivery', 'stopped'))
  const previous = process()
  const duplicate = callFrame('delivery', 'stopped')
  delete duplicate.data.data.status_message
  await replay.close(
    callFrame('temporary', 'stopped', 'earlier-attempt'),
    callFrame('unrelated', 'stopped'),
    { ...callFrame('temporary', 'stopped'), workflow_run_id: 'another-run' },
    duplicate,
    callFrame('delivery', 'stop_unconfirmed'),
    callFrame('temporary', 'failed'),
  )
  expect(previous?.tracing[0]?.subagentCalls?.[1]?.status).toBe('queued')
  expect(calls()).toMatchObject([
    {
      call_id: 'delivery',
      status: 'stopped',
      status_message: 'Stopped because the parent run ended.',
    },
    { call_id: 'temporary', status: 'failed' },
  ])
  expect(store.getState().messageLogItem).toMatchObject({ workflowProcess: process() })
  await advance(6000)
  expect(signal.aborted).toBe(false)
  expect(mocks.events.mock.calls[0]![0].signal.aborted).toBe(false)
  expect(mocks.inspect).toHaveBeenCalledOnce()
})

it('ignores stale empty snapshots without replacing the open log', async () => {
  const { original, replay, calls, store } = await stopPreview(
    callFrame('delivery', 'running'),
    callFrame('temporary', 'queued'),
  )
  await advance(1500)
  await replay.close(callFrame('delivery', 'stop_unconfirmed'), callFrame('temporary', 'failed'))
  const log = store.getState().messageLogItem
  await original.close(callFrame('delivery', 'running'), callFrame('temporary', 'running'))
  expect(calls()?.map((call) => call.status)).toEqual(['stop_unconfirmed', 'failed'])
  expect(store.getState().messageLogItem).toBe(log)
})

it('cancels a redundant in-flight replay without interrupting original completion', async () => {
  const { original, replay, completed, calls } = await stopPreview(callFrame('delivery', 'running'))
  await advance(1500)
  await original.close(callFrame('delivery', 'stopped'))
  expect(mocks.events.mock.calls[0]![0].signal.aborted).toBe(true)
  await replay.close(callFrame('delivery', 'failed'))
  expect(calls()?.[0]?.status).toBe('stopped')
  expect(completed).toHaveBeenCalledOnce()
  expect(mocks.inspect).toHaveBeenCalledOnce()
})

it('retires the pending replay when the preview closes without leaving the editor', async () => {
  const { original, signal, store, completed } = await stopPreview()
  act(() => store.getState().debugPreviewController.abort())
  await advance(6000)
  await original.close()
  expect(signal.aborted).toBe(true)
  expect(mocks.events).not.toHaveBeenCalled()
  expect(completed).not.toHaveBeenCalled()
  expect(mocks.inspect).not.toHaveBeenCalled()
})

it('cancels an in-flight status request when closing the preview without leaving the editor', async () => {
  const pending = createDeferred<Awaited<ReturnType<typeof getCallStatuses>>>()
  getCallStatuses.mockReturnValueOnce(pending.promise)
  const { store, original } = await stopPreview(callFrame('delivery', 'running'))
  await original.close()
  act(() => store.getState().debugPreviewController.abort())
  expect(getCallStatuses.mock.calls[0]?.[1]?.signal?.aborted).toBe(true)
  pending.resolve({ workflow_run_id: 'first', items: [], next_call_id: null })
  await advance(3000)
  expect(getCallStatuses).toHaveBeenCalledOnce()
})

it('discards status pages for a different workflow run and stops polling', async () => {
  getCallStatuses.mockResolvedValue({ workflow_run_id: 'other', items: [], next_call_id: null })
  const { original } = await stopPreview(callFrame('delivery', 'running'))
  await original.close()
  await advance(3000)
  expect(getCallStatuses).toHaveBeenCalledOnce()
})

it('abandons a cyclic cursor chain and retries from the beginning on the next poll', async () => {
  const page = { workflow_run_id: 'first', items: [] }
  getCallStatuses
    .mockResolvedValueOnce({ ...page, next_call_id: 'one' })
    .mockResolvedValueOnce({ ...page, next_call_id: 'two' })
    .mockResolvedValueOnce({ ...page, next_call_id: 'one' })
  const { original } = await stopPreview(callFrame('delivery', 'running'))
  await original.close()
  expect(getCallStatuses).toHaveBeenCalledTimes(3)
  await advance(1000)
  expect(getCallStatuses.mock.calls.map(([input]) => input.query?.after_call_id)).toEqual([
    undefined,
    'one',
    'two',
    undefined,
  ])
})

it('retires both streams and pending child confirmation before the next preview', async () => {
  const pending = createDeferred<Awaited<ReturnType<typeof getCallStatuses>>>()
  getCallStatuses.mockReturnValueOnce(pending.promise)
  const { send, result, original, replay, signal, completed } = await stopPreview(
    callFrame('delivery', 'running'),
  )
  await advance(1500)
  const second = send('second')
  second.start()
  expect(signal.aborted).toBe(true)
  expect(mocks.events.mock.calls[0]![0].signal.aborted).toBe(true)
  expect(getCallStatuses.mock.calls[0]?.[1]?.signal?.aborted).toBe(true)
  pending.resolve({ workflow_run_id: 'first', items: [], next_call_id: null })
  await original.close(callFrame('delivery', 'stopped'))
  await replay.close()
  await advance(2000)
  expect(getCallStatuses).toHaveBeenCalledOnce()
  expect(completed).not.toHaveBeenCalled()
  expect(mocks.inspect).not.toHaveBeenCalled()
  expect(result.current.isResponding).toBe(true)
  expect(result.current.chatList.at(-1)).toMatchObject({
    id: 'second',
    workflowProcess: { status: 'running', tracing: [] },
  })
})

it('ignores an old replay while another preview is waiting for stop confirmation', async () => {
  const { result, send, replay, original } = await stopPreview()
  await advance(1500)
  const nextReplay = terminalFrames('second')
  mocks.events.mockResolvedValueOnce(nextReplay.frames())
  const second = send('second')
  second.start()
  await act(async () => result.current.handleStop())
  await advance(1500)
  await replay.close()
  await original.close()
  expect(second.signal.aborted).toBe(false)
  expect(result.current.chatList.at(-1)).toMatchObject({
    id: 'second',
    workflowProcess: { status: 'stop_unconfirmed' },
  })
  await nextReplay.close()
  expect(mocks.inspect).toHaveBeenCalledOnce()
  expect(result.current.chatList.at(-1)).toMatchObject({
    id: 'second',
    content: 'Partial',
    workflowProcess: { status: 'stopped' },
  })
})
