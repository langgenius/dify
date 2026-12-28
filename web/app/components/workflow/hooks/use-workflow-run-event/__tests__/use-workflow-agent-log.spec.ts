import type {
  CallLogMessage,
  ConsoleCallLogDetail,
} from '@dify/contracts/api/console/apps/types.gen'
import type { AgentLogResponse, AgentLogStreamData } from '@/types/workflow'
import { act } from '@testing-library/react'
import { createNodeTracing } from '../../../__tests__/fixtures'
import { baseRunningData, renderWorkflowHook } from '../../../__tests__/workflow-test-env'
import { finishNodeTrace } from '../../../run/utils/update-tracing'
import { applyCallStatuses, indexCallStatuses } from '../../preview-call-status'
import { recordAgentTraceLog, useWorkflowAgentLog } from '../use-workflow-agent-log'

const event = (id: string, overrides: Partial<AgentLogStreamData> = {}): AgentLogResponse => ({
  task_id: 'task-1',
  event: 'agent_log',
  data: {
    node_execution_id: 'execution-1',
    node_id: 'n1',
    id,
    label: 'Tool call',
    data: { result: 'initial' },
    status: 'start',
    ...overrides,
  },
})

const callMessage = (sequence: number): CallLogMessage => ({
  sequence,
  created_at: '2026-12-14T01:00:00Z',
  type: 'progress',
  role: 'subagent',
  payload: { text: `Message ${sequence}` },
})

const runningCall: ConsoleCallLogDetail = {
  call_id: 'call-1',
  target_kind: 'dify',
  target_id: 'agent-1',
  status: 'running',
  status_details: { lifecycle_status: 'running' },
  reply_state: 'pending',
  created_at: '2026-12-14T01:00:00Z',
}

it.each([undefined, { total_tokens: 0, total_price: 0, currency: 'USD' }])(
  'initializes logs without dropping execution metadata (%j)',
  (execution_metadata) => {
    const { result, store } = renderWorkflowHook(useWorkflowAgentLog, {
      initialStoreState: {
        workflowRunningData: baseRunningData({
          tracing: [createNodeTracing({ id: 'execution-1', node_id: 'n1', execution_metadata })],
        }),
      },
    })
    const incoming = event('m1')
    act(() => result.current.handleWorkflowAgentLog(incoming))
    expect(store.getState().workflowRunningData!.tracing![0]!.execution_metadata).toEqual({
      ...execution_metadata,
      agent_log: [
        {
          node_execution_id: 'execution-1',
          message_id: 'm1',
          node_id: 'n1',
          label: 'Tool call',
          data: { result: 'initial' },
          status: 'start',
        },
      ],
    })
  },
)

it('merges log updates into their execution when another round ran the same node', () => {
  const first = event('m1', { metadata: { provider: 'test-provider' } })
  const other = createNodeTracing({ id: 'execution-0', node_id: 'n1' })
  const { result, store } = renderWorkflowHook(useWorkflowAgentLog, {
    initialStoreState: {
      workflowRunningData: baseRunningData({
        tracing: [other, createNodeTracing({ id: 'execution-1', node_id: 'n1' })],
      }),
    },
  })
  const second = event('m2')
  act(() => {
    result.current.handleWorkflowAgentLog(first)
    result.current.handleWorkflowAgentLog(second)
  })
  const updated = event('m1', { status: 'success', data: { result: 'completed' } })
  act(() => result.current.handleWorkflowAgentLog(updated))
  const traces = store.getState().workflowRunningData!.tracing!
  expect(traces[1]!.execution_metadata!.agent_log).toEqual([
    {
      node_execution_id: 'execution-1',
      message_id: 'm1',
      node_id: 'n1',
      label: 'Tool call',
      data: { result: 'completed' },
      status: 'success',
    },
    {
      node_execution_id: 'execution-1',
      message_id: 'm2',
      node_id: 'n1',
      label: 'Tool call',
      data: { result: 'initial' },
      status: 'start',
    },
  ])
  expect(traces[0]).toEqual(other)
})

it('records Agent V2 tool snapshots in node tracing with their kind and icon', () => {
  const tracing = createNodeTracing({ id: 'execution-1', node_id: 'n1' })
  const { result, store } = renderWorkflowHook(useWorkflowAgentLog, {
    initialStoreState: {
      workflowRunningData: baseRunningData({ tracing: [tracing] }),
    },
  })
  const icon = { content: '🔎', background: '#fff' }
  act(() =>
    result.current.handleWorkflowAgentLog(
      event('tool-1', {
        metadata: { agent_node_version: '2', kind: 'tool', icon },
        data: { tool_name: 'search', tool_call_id: 'call-1' },
      }),
    ),
  )
  const agentLog = store.getState().workflowRunningData!.tracing![0]!.execution_metadata?.agent_log
  expect(agentLog).toEqual([
    expect.objectContaining({
      message_id: 'tool-1',
      metadata: { agent_node_version: '2', kind: 'tool', icon },
    }),
  ])
})

it('does not overwrite saved Agent V2 metadata with a late legacy event', () => {
  const agent_log = { agent_backend: {}, action_logs: [] }
  const tracing = createNodeTracing({
    id: 'execution-1',
    node_id: 'n1',
    execution_metadata: { total_tokens: 0, total_price: 0, currency: 'USD', agent_log },
  })
  const { result, store } = renderWorkflowHook(useWorkflowAgentLog, {
    initialStoreState: {
      workflowRunningData: baseRunningData({ tracing: [tracing] }),
    },
  })

  act(() => result.current.handleWorkflowAgentLog(event('legacy')))
  expect(store.getState().workflowRunningData!.tracing![0]!.execution_metadata?.agent_log).toEqual(
    agent_log,
  )
})

it('retains ordered subagent exchanges for the exact attempt after its node finishes', () => {
  const otherAttempt = createNodeTracing({
    id: 'execution-1',
    node_execution_id: 'execution-0',
    node_id: 'n1',
  })
  const currentAttempt = createNodeTracing({
    id: 'recorded-1',
    node_execution_id: 'execution-1',
    node_id: 'n1',
  })
  const tracing = [otherAttempt, currentAttempt]
  const terminalCall: ConsoleCallLogDetail = {
    ...runningCall,
    status: 'succeeded',
    status_details: { lifecycle_status: 'succeeded' },
    reply_state: 'received',
    output: 'Done',
  }
  for (const snapshot of [
    { ...runningCall, messages: [callMessage(1), callMessage(2)] },
    {
      ...terminalCall,
      messages: [callMessage(3), callMessage(2)],
      files: [{ reference: 'file-1', name: 'quote.txt', mime_type: 'text/plain', size: 24 }],
    },
  ]) {
    recordAgentTraceLog(
      tracing,
      event(snapshot.call_id, {
        metadata: { type: 'agent_call' },
        status: snapshot.status,
        data: snapshot,
      }).data,
    )
  }

  finishNodeTrace(
    tracing,
    createNodeTracing({ id: 'execution-1', node_id: 'n1', status: 'succeeded' }),
  )

  expect(tracing[0]?.subagentCalls).toBeUndefined()
  expect(tracing[1]?.subagentCalls?.[0]?.files).toBeUndefined()
  expect(tracing[1]?.execution_metadata?.agent_log).toBeUndefined()
  expect(tracing[1]?.subagentCalls).toEqual([
    expect.objectContaining({
      ...terminalCall,
      messages: [callMessage(1), callMessage(2), callMessage(3)],
    }),
  ])
})

it('matches a stopped preview child to its graph attempt and ignores late unknown outcomes', () => {
  const graph = 'cb08535e-26c8-4287-8e24-21dc0bec4ca3'
  const id = '74a7f0ae-90ec-4dcb-95ee-4bce272b140a'
  const confirmedAt = '2026-12-14T01:00:03Z'
  const call = { ...runningCall, call_id: id.replaceAll('-', '').toUpperCase() }
  const earlier = createNodeTracing({ id: 'earlier', node_id: 'n1', subagentCalls: [call] })
  const attempt = createNodeTracing({
    id: graph.replaceAll('-', '').toUpperCase(),
    node_id: 'n1',
    subagentCalls: [call, { ...runningCall, call_id: 'sibling' }],
  })
  const lookup = indexCallStatuses([
    {
      call_id: id,
      node_id: 'n1',
      node_execution_id: 'persisted',
      graph_node_execution_id: graph,
      status: 'stopped',
      stop_requested_at: null,
      stop_confirmed_at: confirmedAt,
      terminal_at: confirmedAt,
    },
  ])
  applyCallStatuses([earlier, attempt], lookup)
  recordAgentTraceLog(
    [attempt],
    event(call.call_id, {
      node_execution_id: attempt.id,
      metadata: { type: 'agent_call' },
      data: {
        ...call,
        status: 'outcome_unknown',
        status_details: { lifecycle_status: 'outcome_unknown' },
      },
    }).data,
  )
  expect(earlier.subagentCalls).toEqual([call])
  expect(attempt.subagentCalls).toMatchObject([
    { status: 'stopped', status_details: { terminal_at: confirmedAt } },
    { status: 'running' },
  ])
})

it('routes by node_execution_id so parallel branches with the same node_id do not collide', () => {
  const { result, store } = renderWorkflowHook(useWorkflowAgentLog, {
    initialStoreState: {
      workflowRunningData: baseRunningData({
        tracing: [
          createNodeTracing({ id: 'exec-a', node_id: 'n1', execution_metadata: {} }),
          createNodeTracing({ id: 'exec-b', node_id: 'n1', execution_metadata: {} }),
        ],
      }),
    },
  })

  act(() =>
    result.current.handleWorkflowAgentLog(
      event('m1', { node_id: 'n1', node_execution_id: 'exec-b' }),
    ),
  )

  const tracing = store.getState().workflowRunningData!.tracing!
  expect(tracing[0]?.execution_metadata?.agent_log).toBeUndefined()
  expect(tracing[1]?.execution_metadata?.agent_log).toHaveLength(1)
})

it('only publishes missing exchanges from stale call snapshots', () => {
  const trace = createNodeTracing({
    id: 'execution-1',
    node_id: 'n1',
    subagentCalls: [
      {
        ...runningCall,
        status: 'stopped',
        status_details: { lifecycle_status: 'stopped' },
        messages: [callMessage(2)],
      },
    ],
  })
  const { result, store } = renderWorkflowHook(useWorkflowAgentLog, {
    initialStoreState: { workflowRunningData: baseRunningData({ tracing: [trace] }) },
  })
  const replay = (messages: CallLogMessage[]) => {
    act(() =>
      result.current.handleWorkflowAgentLog(
        event(runningCall.call_id, {
          metadata: { type: 'agent_call' },
          data: { ...runningCall, messages },
        }),
      ),
    )
  }
  const before = store.getState()
  const old = { ...callMessage(2), payload: { text: 'Old value' } }
  replay([])
  replay([old])
  expect(store.getState()).toBe(before)
  replay([old, callMessage(1)])
  expect(store.getState().workflowRunningData?.tracing?.[0]?.subagentCalls).toMatchObject([
    { status: 'stopped', messages: [callMessage(1), callMessage(2)] },
  ])
})

it('keeps temporary task names on the same call across interleaved updates and continuations', () => {
  const trace = createNodeTracing({ id: 'execution-1', node_id: 'n1' })
  const task = { ...runningCall, target_kind: 'temporary', context_id: 'context-1' }
  for (const data of [
    { ...task, task_name: 'Quote comparison' },
    { ...task, call_id: 'call-2', context_id: 'context-2', task_name: 'Shipping' },
    { ...task, status: 'succeeded', status_details: { lifecycle_status: 'succeeded' } },
    { ...task, call_id: 'call-3', previous_call_id: task.call_id },
  ]) {
    recordAgentTraceLog(
      [trace],
      event(data.call_id, { metadata: { type: 'agent_call' }, data }).data,
    )
  }
  expect(trace.subagentCalls?.map(({ call_id, task_name }) => [call_id, task_name])).toEqual([
    ['call-1', 'Quote comparison'],
    ['call-2', 'Shipping'],
    ['call-3', undefined],
  ])
})

it('keeps the task name and terminal result when replay fills an earlier exchange', () => {
  const trace = createNodeTracing({ id: 'execution-1', node_id: 'n1' })
  const task = { ...runningCall, target_kind: 'temporary', context_id: 'context-1' }
  for (const data of [
    { ...task, task_name: 'Check stock' },
    {
      ...task,
      status: 'stopped',
      status_details: { lifecycle_status: 'stopped' },
      status_message: 'Stopped on request.',
      messages: [callMessage(2)],
    },
    { ...task, task_name: 'Stale name', messages: [callMessage(1)] },
  ]) {
    recordAgentTraceLog(
      [trace],
      event(data.call_id, { metadata: { type: 'agent_call' }, data }).data,
    )
  }
  expect(trace.subagentCalls).toMatchObject([
    {
      status: 'stopped',
      task_name: 'Check stock',
      status_message: 'Stopped on request.',
      messages: [callMessage(1), callMessage(2)],
    },
  ])
})

it('keeps viewer-scoped files and the failure message on a live call', () => {
  const trace = createNodeTracing({ id: 'execution-1', node_id: 'n1' })
  const call: ConsoleCallLogDetail = {
    ...runningCall,
    status: 'failed',
    status_details: { lifecycle_status: 'failed' },
    error_message: 'Request timed out.',
    files: [
      {
        reference: 'file-1',
        name: 'quote.txt',
        mime_type: 'text/plain',
        size: 24,
        availability: 'deleted',
      },
    ],
  }
  recordAgentTraceLog(
    [trace],
    event(call.call_id, { metadata: { type: 'agent_call' }, data: call }).data,
  )

  expect(trace.subagentCalls?.[0]).toMatchObject(call)
})

it('does not treat a malformed subagent call frame as tool activity', () => {
  const trace = createNodeTracing({ id: 'execution-1', node_id: 'n1' })
  const incoming = event('malformed', { metadata: { type: 'agent_call' } })

  recordAgentTraceLog([trace], incoming.data)

  expect(trace.subagentCalls).toBeUndefined()
  expect(trace.execution_metadata?.agent_log).toBeUndefined()
})

it('preserves input truncation metadata when a log arrives after node completion', () => {
  const agentLog = {
    input_text_truncations: [
      {
        selector: ['start', 'text'],
        original_characters: 4500,
        limit: 4000,
        sent_characters: 4000,
      },
    ],
  }
  const tracing = createNodeTracing({
    id: 'execution-1',
    node_id: 'n1',
    execution_metadata: { agent_log: agentLog },
  })
  const { result, store } = renderWorkflowHook(useWorkflowAgentLog, {
    initialStoreState: { workflowRunningData: baseRunningData({ tracing: [tracing] }) },
  })

  act(() => result.current.handleWorkflowAgentLog(event('late-message')))

  expect(store.getState().workflowRunningData?.tracing?.[0]?.execution_metadata?.agent_log).toEqual(
    agentLog,
  )
})
