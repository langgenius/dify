import type { useWorkflowRun } from '@/app/components/workflow/hooks/use-workflow-run'
import { act } from '@testing-library/react'
import { renderWorkflowFlowHook as renderHook } from '@/app/components/workflow/__tests__/workflow-test-env'
import { createDeferred } from '@/test/deferred'
import { useChat } from '../../hooks'

type Callbacks = NonNullable<Parameters<ReturnType<typeof useWorkflowRun>['handleRun']>[1]>
const mocks = vi.hoisted(() => ({ run: vi.fn(), inspect: vi.fn(), events: vi.fn() }))
vi.mock('@/service/event-stream', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/event-stream')>()),
  streamEvents: mocks.events,
}))
beforeEach(() => vi.resetAllMocks())
afterEach(() => {
  vi.useRealTimers()
})

const hooksStoreProps = {
  handleRun: mocks.run,
  fetchInspectVars: mocks.inspect,
}

it.each(['handleStop', 'handleRestart'] as const)(
  '%s aborts an active run, stops its server task and resets iteration counters',
  (operation) => {
    const controller = new AbortController()
    const stopChat = vi.fn()
    mocks.run.mockImplementation((_params: unknown, callbacks: Callbacks) => {
      callbacks.getAbortController!(controller)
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
    expect(controller.signal.aborted).toBe(true)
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
  const hook = renderHook(() => useChat({}, undefined, undefined, stopChat), { hooksStoreProps })
  function send(id: string) {
    act(() => {
      hook.result.current.handleSend({ query: id }, {})
    })
    const callbacks = mocks.run.mock.lastCall![1] as Callbacks
    const controller = new AbortController()
    callbacks.getAbortController!(controller)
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
    return { controller, callbacks, start }
  }
  return { ...hook, send }
}

it('keeps preview streaming after a rejected stop and allows a retry for the same task', async () => {
  vi.useFakeTimers()
  const pending = createDeferred()
  const stop = vi.fn().mockReturnValueOnce(pending.promise).mockResolvedValue({ result: 'success' })
  const { result, send } = renderPreview(stop)
  const { start, controller, callbacks } = send('first')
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
  expect(controller.signal.aborted).toBe(false)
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
  expect(controller.signal.aborted).toBe(true)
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
  expect(first.controller.signal.aborted).toBe(true)
  expect(stop).toHaveBeenCalledOnce()
  const second = send('second')
  second.start()
  await act(async () => {
    pending.resolve()
    await vi.advanceTimersByTimeAsync(6000)
  })
  expect(second.controller.signal.aborted).toBe(false)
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
  const { controller } = send('first')
  act(() => {
    result.current.handleStop()
  })
  expect(stop).not.toHaveBeenCalled()
  expect(controller.signal.aborted).toBe(true)
  expect(result.current.isResponding).toBe(false)
  expect(result.current.chatList.at(-1)?.isError).toBeFalsy()
})

it('ignores an old replay while another preview is waiting for stop confirmation', async () => {
  vi.useFakeTimers()
  const { result, send } = renderPreview(vi.fn().mockResolvedValue({ result: 'success' }))
  async function stopRun(id: string) {
    const preview = send(id)
    preview.start()
    await act(async () => {
      result.current.handleStop()
      await vi.advanceTimersByTimeAsync(1500)
    })
    const replay = mocks.events.mock.lastCall![1] as Callbacks
    return {
      controller: preview.controller,
      confirm: () => {
        replay.onWorkflowFinished!({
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
        })
      },
    }
  }
  const first = await stopRun('first')
  const second = await stopRun('second')
  act(first.confirm)
  expect(second.controller.signal.aborted).toBe(false)
  expect(result.current.chatList.at(-1)).toMatchObject({
    id: 'second',
    workflowProcess: { status: 'stop_unconfirmed' },
  })
  act(second.confirm)
  expect(second.controller.signal.aborted).toBe(true)
  expect(result.current.chatList.at(-1)).toMatchObject({
    id: 'second',
    content: 'Partial',
    workflowProcess: { status: 'stopped' },
  })
})
