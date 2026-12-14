import type {
  WorkflowRunDetailResponse,
  WorkflowRunNodeExecutionResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import { focusManager } from '@tanstack/react-query'
import { act } from '@testing-library/react'
import {
  baseRunningData,
  renderWorkflowFlowHook,
} from '@/app/components/workflow/__tests__/workflow-test-env'
import { createDeferred } from '@/test/deferred'
import { useExternalWaitRun } from '../use-external-wait-run'

const api = vi.hoisted(() => ({
  run: vi.fn<
    typeof import('@/service/console').consoleClient.apps.byAppId.workflowRuns.byRunId.get
  >(),
  nodes:
    vi.fn<
      typeof import('@/service/console').consoleClient.apps.byAppId.workflowRuns.byRunId.nodeExecutions.get
    >(),
}))
// boundary: generated Console read operations only; the workflow store and polling owner stay real.
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.byAppId.workflowRuns.byRunId.get': api.run,
      'apps.byAppId.workflowRuns.byRunId.nodeExecutions.get': api.nodes,
    }),
  }
})

function run(status = 'paused', id = 'run-1'): WorkflowRunDetailResponse {
  return {
    id,
    status,
    inputs: {},
    outputs: status === 'succeeded' ? { answer: 'Real output' } : null,
    graph: {},
    total_tokens: null,
  }
}
function node(status = 'paused'): WorkflowRunNodeExecutionResponse {
  return {
    id: 'execution-1',
    node_id: 'external',
    node_type: 'agent',
    status,
    process_data: { external_invocation_id: 'invocation-1' },
  }
}
const initialStoreState = () => ({
  workflowRunningData: baseRunningData({
    result: { id: 'run-1', status: 'paused', external_wait: true },
  }),
})

beforeEach(({ onTestFinished }) => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] })
  onTestFinished(() => {
    vi.useRealTimers()
    focusManager.setFocused(undefined)
  })
  api.run.mockReset().mockResolvedValue(run())
  api.nodes.mockReset().mockResolvedValue({ data: [node()] })
})

it('polls the same run through paused/running until terminal, preserving missing token totals', async () => {
  api.run
    .mockResolvedValueOnce(run())
    .mockResolvedValueOnce(run('running'))
    .mockResolvedValue(run('succeeded'))
  api.nodes
    .mockResolvedValueOnce({ data: [node()] })
    .mockResolvedValue({ data: [node('succeeded')] })
  const complete = vi.fn()
  const { store } = renderWorkflowFlowHook(() => useExternalWaitRun('app-1', complete), {
    initialStoreState: initialStoreState(),
  })
  await act(async () => {})
  expect(store.getState().workflowRunningData?.result.status).toBe('paused')
  expect(store.getState().workflowRunningData?.result.outputs).toBeUndefined()
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1500)
  })
  expect(store.getState().workflowRunningData?.result.status).toBe('running')
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1500)
  })
  expect(store.getState().workflowRunningData?.result).toMatchObject({
    status: 'succeeded',
    outputs: '{"answer":"Real output"}',
  })
  expect(store.getState().workflowRunningData?.result.total_tokens).toBeUndefined()
  expect(store.getState().workflowRunningData?.tracing?.[0]?.status).toBe('succeeded')
  expect(api.run).toHaveBeenCalledTimes(3)
  expect(api.run.mock.calls.every(([input]) => input.params.run_id === 'run-1')).toBe(true)
  expect(complete).toHaveBeenCalledOnce()
  await act(async () => {
    await vi.advanceTimersByTimeAsync(10000)
  })
  expect(api.run).toHaveBeenCalledTimes(3)
})

it('starts both reads in parallel and ignores late responses after the run stops', async () => {
  const pending = createDeferred<WorkflowRunDetailResponse>()
  api.run.mockReturnValueOnce(pending.promise)
  const { store } = renderWorkflowFlowHook(() => useExternalWaitRun('app-1', vi.fn()), {
    initialStoreState: initialStoreState(),
  })
  await act(async () => {
    await vi.advanceTimersByTimeAsync(5000)
  })
  expect(api.run).toHaveBeenCalledOnce()
  expect(api.nodes).toHaveBeenCalledOnce()
  act(() =>
    store
      .getState()
      .setWorkflowRunningData(
        baseRunningData({ result: { id: 'run-1', status: 'stopped', external_wait: true } }),
      ),
  )
  await act(async () => {
    pending.resolve(run('succeeded'))
  })
  expect(store.getState().workflowRunningData?.result.status).toBe('stopped')
  expect(api.nodes).toHaveBeenCalledOnce()
})

it('leaves genuine human input pauses with the existing human resume owner', async () => {
  renderWorkflowFlowHook(() => useExternalWaitRun('app-1', vi.fn()), {
    initialStoreState: {
      workflowRunningData: baseRunningData({
        result: { id: 'run-1', status: 'paused', external_wait: true, human_input_wait: true },
      }),
    },
  })
  await act(async () => {
    await vi.advanceTimersByTimeAsync(5000)
  })
  expect(api.run).not.toHaveBeenCalled()
})

it('hands a Human Input node reached after external wait to the resume stream once', async () => {
  const humanInput = {
    id: 'form-execution',
    node_id: 'request-approval',
    node_type: 'human-input',
    status: 'paused',
  }
  api.nodes
    .mockResolvedValueOnce({ data: [node()] })
    .mockResolvedValueOnce({ data: [node('succeeded'), humanInput] })
  const resume = vi.fn()
  const complete = vi.fn()
  const { store } = renderWorkflowFlowHook(
    () => useExternalWaitRun('app-1', complete, undefined, resume),
    { initialStoreState: initialStoreState() },
  )
  await act(async () => {})
  expect(store.getState().workflowRunningData?.result.external_wait).toBe(true)
  await act(async () => {
    await vi.advanceTimersByTimeAsync(5000)
  })
  expect(store.getState().workflowRunningData?.result).toMatchObject({
    status: 'paused',
    external_wait: false,
    human_input_wait: true,
  })
  expect(resume).toHaveBeenCalledExactlyOnceWith('run-1')
  expect(api.run).toHaveBeenCalledTimes(2)
  expect(complete).not.toHaveBeenCalled()
})

it('discards the prior observer immediately when a new command begins before draft saving finishes', async () => {
  const pending = createDeferred<WorkflowRunDetailResponse>()
  const snapshot = vi.fn()
  const complete = vi.fn()
  api.run.mockReturnValueOnce(pending.promise)
  const { result, store } = renderWorkflowFlowHook(
    () => useExternalWaitRun('app-1', complete, snapshot),
    { initialStoreState: initialStoreState() },
  )
  act(() => result.current())
  act(() => store.setState({ historyWorkflowData: undefined }))
  await act(async () => {
    pending.resolve(run('succeeded'))
  })
  await act(async () => {
    await vi.advanceTimersByTimeAsync(5000)
  })
  expect(api.run).toHaveBeenCalledOnce()
  expect(api.nodes).toHaveBeenCalledOnce()
  expect(snapshot).not.toHaveBeenCalled()
  expect(complete).not.toHaveBeenCalled()
})

it('keeps background tabs idle and publishes a snapshot only when the read model changes', async () => {
  const snapshot = vi.fn()
  const complete = vi.fn()
  renderWorkflowFlowHook(() => useExternalWaitRun('app-1', complete, snapshot), {
    initialStoreState: initialStoreState(),
  })
  await act(async () => {})
  expect(snapshot).toHaveBeenCalledOnce()
  act(() => focusManager.setFocused(false))
  await act(async () => vi.advanceTimersByTimeAsync(4500))
  expect(api.run).toHaveBeenCalledOnce()
  act(() => focusManager.setFocused(true))
  await act(async () => vi.advanceTimersByTimeAsync(1500))
  expect(api.run.mock.calls.length).toBeGreaterThan(1)
  expect(snapshot).toHaveBeenCalledOnce()
})
