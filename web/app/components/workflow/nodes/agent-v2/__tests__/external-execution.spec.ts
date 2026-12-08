import {
  getExternalAgentCancellationDetails,
  getExternalAgentInvocationId,
  hasExternalWaitReason,
  hasHumanInputWaitReason,
  isExternalAgentExecutionForBinding,
  isExternalWaitExecution,
  isExternalWaitOnly,
  wasExternalAgentCancellationSent,
} from '../execution'

it('resolves the production and node-debug invocation references without treating native logs as A2A traces', () => {
  expect(
    getExternalAgentInvocationId({ process_data: { external_invocation_id: 'direct-id' } }),
  ).toBe('direct-id')
  expect(
    getExternalAgentInvocationId({
      process_data: JSON.stringify({ external_invocation_id: 'json-id' }),
    }),
  ).toBe('json-id')
  expect(
    getExternalAgentInvocationId({
      execution_metadata: { agent_log: { invocation_id: 'metadata-id' } },
    }),
  ).toBe('metadata-id')
  expect(
    getExternalAgentInvocationId({ execution_metadata: { agent_log: [{ message_id: 'native' }] } }),
  ).toBeUndefined()
})

it('reads external cancellation details from execution_metadata.agent_log with legacy process_data fallback', () => {
  expect(getExternalAgentCancellationDetails({})).toBeUndefined()
  expect(
    getExternalAgentCancellationDetails({
      execution_metadata: { agent_log: { invocation_id: 'inv-1', external_task_id: 'task-1' } },
    }),
  ).toBeUndefined()
  expect(
    getExternalAgentCancellationDetails({
      execution_metadata: {
        agent_log: {
          invocation_id: 'inv-1',
          external_task_id: 'task-072',
          cancel_request_sent: true,
        },
      },
    }),
  ).toEqual({ externalTaskId: 'task-072' })
  expect(
    getExternalAgentCancellationDetails({
      process_data: { external_agent_cancellation_requested: true },
    }),
  ).toEqual({ externalTaskId: undefined })
  expect(
    wasExternalAgentCancellationSent({
      execution_metadata: { agent_log: { cancel_request_sent: true } },
    }),
  ).toBe(true)
})

it('requires both the agent identity and a start time after the binding second for an untracked run', () => {
  const bindingEpoch = '00000000-07d1-7000-8000-000000000000'
  const metadata = { agent_log: { agent_id: 'current-agent' } }

  expect(
    isExternalAgentExecutionForBinding(
      { created_at: 3, execution_metadata: metadata },
      'current-agent',
      bindingEpoch,
    ),
  ).toBe(true)
  expect(
    isExternalAgentExecutionForBinding(
      { created_at: 2, execution_metadata: metadata },
      'current-agent',
      bindingEpoch,
    ),
  ).toBe(false)
  expect(
    isExternalAgentExecutionForBinding(
      { created_at: 3, execution_metadata: metadata },
      'rebound-agent',
      bindingEpoch,
    ),
  ).toBe(false)
  expect(isExternalAgentExecutionForBinding({ created_at: 3 }, 'current-agent', bindingEpoch)).toBe(
    false,
  )
})

it('distinguishes engine external waits from both human input reason versions and mixed pauses', () => {
  expect(hasExternalWaitReason([{ TYPE: 'external_wait' }])).toBe(true)
  expect(hasHumanInputWaitReason([{ TYPE: 'external_wait' }])).toBe(false)
  expect(hasHumanInputWaitReason([{ TYPE: 'hitl_required' }])).toBe(true)
  expect(hasHumanInputWaitReason([{ TYPE: 'human_input_required' }])).toBe(true)
  expect(hasExternalWaitReason([{ TYPE: 'hitl_required' }, { TYPE: 'external_wait' }])).toBe(true)
})

it('requires a nonempty set of only external waits before displaying a paused workflow as running', () => {
  expect(isExternalWaitOnly([{ TYPE: 'external_wait' }])).toBe(true)
  expect(isExternalWaitOnly([{ TYPE: 'external_wait' }, { TYPE: 'external_wait' }])).toBe(true)
  expect(isExternalWaitOnly([{ TYPE: 'external_wait' }, { TYPE: 'human_input_required' }])).toBe(
    false,
  )
  expect(isExternalWaitOnly([{ TYPE: 'external_wait' }, { TYPE: 'scheduled' }])).toBe(false)
  expect(isExternalWaitOnly([])).toBe(false)
  expect(isExternalWaitOnly(undefined)).toBe(false)
})

it('identifies the waiting execution without matching another loop execution of the same node', () => {
  const reasons = [{ TYPE: 'external_wait', node_id: 'agent', execution_id: 'execution-2' }]
  expect(isExternalWaitExecution(reasons, 'execution-2')).toBe(true)
  expect(isExternalWaitExecution(reasons, 'execution-1')).toBe(false)
  expect(isExternalWaitExecution(reasons, 'live-event', 'execution-2')).toBe(true)
  expect(
    isExternalWaitExecution(
      [...reasons, { TYPE: 'scheduled', execution_id: 'execution-2' }],
      'execution-2',
    ),
  ).toBe(false)
})
