import type { WorkflowFinishedResponse } from '@/types/workflow'
import { createNodeTracing } from '../../../__tests__/fixtures'
import { baseRunningData } from '../../../__tests__/workflow-test-env'
import { useWorkflowFinished } from '../use-workflow-finished'
import { renderRunEventHook } from './test-helpers'

describe('useWorkflowFinished', () => {
  it('merges data into result and activates result tab for single string output', () => {
    const { result, store } = renderRunEventHook(() => useWorkflowFinished(), {
      initialStoreState: { workflowRunningData: baseRunningData() },
    })

    result.current.handleWorkflowFinished({
      data: { status: 'succeeded', outputs: { answer: 'hello' } },
    } as WorkflowFinishedResponse)

    const state = store.getState().workflowRunningData!
    expect(state.result.status).toBe('succeeded')
    expect(state.resultTabActive).toBe(true)
    expect(state.resultText).toBe('hello')
  })

  it('preserves child calls, completed nodes and real errors when stop is confirmed late', () => {
    const { result, store } = renderRunEventHook(() => useWorkflowFinished(), {
      initialStoreState: {
        workflowRunningData: baseRunningData({
          tracing: [
            createNodeTracing({ status: 'succeeded' }),
            createNodeTracing({ status: 'failed', error: 'Service unavailable' }),
            createNodeTracing({ status: 'failed', error: 'Aborted: User requested stop' }),
            createNodeTracing({
              status: 'running',
              subagentCalls: [
                {
                  call_id: 'call-1',
                  target_kind: 'dify',
                  target_id: 'agent-1',
                  status: 'running',
                  status_details: { lifecycle_status: 'running' },
                  reply_state: 'pending',
                  created_at: '2026-12-14T01:00:00Z',
                },
              ],
            }),
          ],
        }),
      },
    })
    result.current.handleWorkflowStopped(false)
    expect(store.getState().workflowRunningData?.tracing?.map((trace) => trace.status)).toEqual([
      'succeeded',
      'failed',
      'failed',
      'stop_unconfirmed',
    ])
    result.current.handleWorkflowStopped(true)
    const tracing = store.getState().workflowRunningData?.tracing
    expect(tracing?.map((trace) => trace.status)).toEqual([
      'succeeded',
      'failed',
      'stopped',
      'stopped',
    ])
    expect(tracing?.[3]?.subagentCalls).toMatchObject([{ call_id: 'call-1', status: 'running' }])
  })

  it('does not activate the result tab for multi-key outputs', () => {
    const { result, store } = renderRunEventHook(() => useWorkflowFinished(), {
      initialStoreState: { workflowRunningData: baseRunningData() },
    })

    result.current.handleWorkflowFinished({
      data: { status: 'succeeded', outputs: { a: 'hello', b: 'world' } },
    } as WorkflowFinishedResponse)

    const state = store.getState().workflowRunningData!
    expect(state.result.status).toBe('succeeded')
    expect(state.resultTabActive).toBe(false)
    expect(state.resultText).toBe('')
  })
})
