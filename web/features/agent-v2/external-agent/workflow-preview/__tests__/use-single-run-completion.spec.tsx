import type { EditorResource } from '@/app/components/workflow/editor-resource/resource'
import { act } from '@testing-library/react'
import { useStoreApi } from 'reactflow'
import { createNode } from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowFlowHook } from '@/app/components/workflow/__tests__/workflow-test-env'
import { BlockEnum, NodeRunningStatus } from '@/app/components/workflow/types'
import { lastRunQueryKey } from '@/service/workflow-queries'
import { createExternalAgentAsset } from '@/test/console/external-agents'
import { createTestQueryClient } from '@/test/query-client'
import { createExternalAgentWorkflowPreviewData } from '../defaults'
import { useExternalAgentSingleRunCompletion } from '../use-single-run-completion'

const api = vi.hoisted(() => ({ read: vi.fn() }))
// boundary: replace the remote Last Run GET while retaining the generated observer and graph.
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.get': api.read,
    }),
  }
})

const execution = (status: string, id = 'execution-1', created_at = 2) => ({
  id,
  status,
  created_at,
  process_data: { external_invocation_id: 'invocation-1' },
})

function setup(cachedExecution?: ReturnType<typeof execution>) {
  const resource: EditorResource = {
    kind: 'app',
    appId: 'app-1',
    mode: 'workflow',
    collaborationEnabled: false,
  }
  const external = createExternalAgentAsset()
  const node = createNode({
    id: 'external',
    data: {
      ...createExternalAgentWorkflowPreviewData(external),
      type: BlockEnum.AgentV2,
      _externalSingleRunExecutionId: 'execution-1',
      _singleRunningStatus: NodeRunningStatus.Paused,
    },
  })
  const queryClient = createTestQueryClient()
  onTestFinished(() => queryClient.clear())
  const key = lastRunQueryKey(resource, node.id)
  if (cachedExecution) queryClient.setQueryData(key, cachedExecution)
  const onCompleted = vi.fn(async () => {})
  const { result, rerender } = renderWorkflowFlowHook(
    () => {
      useExternalAgentSingleRunCompletion({
        resource,
        nodeId: node.id,
        executionId: 'execution-1',
        createdAt: 2,
        onCompleted,
      })
      return useStoreApi()
    },
    { resource, queryClient, nodes: [node] },
  )
  return { result, rerender, queryClient, key, onCompleted }
}

beforeEach(() => {
  api.read.mockReset()
})

it('reconciles an external node that finished while its panel was closed once on reopen', () => {
  const finished = execution('succeeded')
  const { result, rerender, queryClient, key, onCompleted } = setup(finished)
  expect(result.current.getState().getNodes()[0]?.data).toMatchObject({
    _externalSingleRunExecutionId: undefined,
    _singleRunningStatus: NodeRunningStatus.Succeeded,
  })
  rerender()
  act(() => queryClient.setQueryData(key, { ...finished, title: 'Completed Agent' }))
  expect(onCompleted).toHaveBeenCalledExactlyOnceWith(finished)
})

function mockPollingClock() {
  vi.useFakeTimers({
    toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'],
  })
  onTestFinished(() => {
    vi.useRealTimers()
  })
}

it('waits through an older execution and a transient read failure before completing once', async () => {
  mockPollingClock()
  api.read
    .mockResolvedValueOnce(execution('succeeded', 'previous', 1))
    .mockResolvedValueOnce(execution('paused'))
    .mockRejectedValueOnce(new Error('Temporary network failure'))
    .mockResolvedValueOnce(execution('running'))
    .mockResolvedValue(execution('succeeded'))
  const { onCompleted } = setup()
  await act(async () => {
    await vi.advanceTimersByTimeAsync(6_001)
  })
  expect(onCompleted).toHaveBeenCalledExactlyOnceWith(execution('succeeded'))
  await act(async () => {
    await vi.advanceTimersByTimeAsync(5_000)
  })
  expect(api.read).toHaveBeenCalledTimes(5)
})

it('stops polling and clears the waiting state when a newer execution supersedes it', async () => {
  mockPollingClock()
  api.read.mockResolvedValue({ id: 'workflow-run', status: 'succeeded', created_at: 3 })
  const { result, onCompleted } = setup(execution('paused'))
  await act(async () => {
    await vi.advanceTimersByTimeAsync(7_500)
  })
  expect(result.current.getState().getNodes()[0]?.data).toMatchObject({
    _externalSingleRunExecutionId: undefined,
    _singleRunningStatus: undefined,
  })
  expect(onCompleted).not.toHaveBeenCalled()
  expect(api.read).toHaveBeenCalledOnce()
})
