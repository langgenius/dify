import type { WorkflowRunNodeExecutionResponse } from '@dify/contracts/api/console/apps/types.gen'

const uuidV7Pattern = /^[\da-f]{8}-[\da-f]{4}-7[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/i

function record(value: unknown): Record<string, unknown> | undefined {
  if (typeof value === 'string') {
    try {
      value = JSON.parse(value)
    } catch {
      return undefined
    }
  }
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : undefined
}

export function getExternalAgentInvocationId(
  execution: Pick<WorkflowRunNodeExecutionResponse, 'process_data' | 'execution_metadata'>,
): string | undefined {
  const direct = record(execution.process_data)?.external_invocation_id
  const metadata = record(record(execution.execution_metadata)?.agent_log)?.invocation_id
  return typeof direct === 'string' && direct
    ? direct
    : typeof metadata === 'string' && metadata
      ? metadata
      : undefined
}

export type ExternalAgentCancellationDetails = {
  externalTaskId?: string
}

export function getExternalAgentCancellationDetails(
  execution: Pick<WorkflowRunNodeExecutionResponse, 'process_data' | 'execution_metadata'>,
): ExternalAgentCancellationDetails | undefined {
  const agentLog = record(record(execution.execution_metadata)?.agent_log)
  const sent =
    agentLog?.cancel_request_sent === true ||
    record(execution.process_data)?.external_agent_cancellation_requested === true
  if (!sent) return undefined
  const taskId = agentLog?.external_task_id
  return {
    externalTaskId: typeof taskId === 'string' && taskId ? taskId : undefined,
  }
}

export function wasExternalAgentCancellationSent(
  execution: Pick<WorkflowRunNodeExecutionResponse, 'process_data' | 'execution_metadata'>,
): boolean {
  return getExternalAgentCancellationDetails(execution) !== undefined
}

export function isExternalAgentExecutionForBinding(
  execution: Pick<WorkflowRunNodeExecutionResponse, 'created_at' | 'execution_metadata'>,
  agentId: string | null | undefined,
  bindingEpoch: string | null | undefined,
): boolean {
  if (
    !agentId ||
    !bindingEpoch ||
    !uuidV7Pattern.test(bindingEpoch) ||
    execution.created_at == null
  )
    return false

  const agentLog = record(record(execution.execution_metadata)?.agent_log)
  if (agentLog?.agent_id !== agentId) return false

  // Last Run exposes whole seconds. An execution in the binding's second may predate it.
  const bindingTimeMs = Number.parseInt(bindingEpoch.slice(0, 13).replace('-', ''), 16)
  return execution.created_at > Math.floor(bindingTimeMs / 1000)
}

export function isExternalAgentWaiting(
  execution: Pick<
    WorkflowRunNodeExecutionResponse,
    'status' | 'process_data' | 'execution_metadata'
  >,
): boolean {
  return execution.status === 'paused' && getExternalAgentInvocationId(execution) !== undefined
}

export function hasExternalWaitReason(reasons: readonly unknown[] | undefined): boolean {
  return reasons?.some((reason) => record(reason)?.TYPE === 'external_wait') ?? false
}

export function isExternalWaitOnly(reasons: readonly unknown[] | undefined): boolean {
  return Boolean(
    reasons?.length && reasons.every((reason) => record(reason)?.TYPE === 'external_wait'),
  )
}

export function isExternalWaitExecution(
  reasons: readonly unknown[],
  executionId: string,
  alternateExecutionId?: string | null,
): boolean {
  const matchingReasons = reasons.filter((reason) => {
    const id = record(reason)?.execution_id
    return typeof id === 'string' && (id === executionId || id === alternateExecutionId)
  })
  return isExternalWaitOnly(matchingReasons)
}

export function hasHumanInputWaitReason(reasons: readonly unknown[] | undefined): boolean {
  return (
    reasons?.some((reason) =>
      ['human_input_required', 'hitl_required'].includes(String(record(reason)?.TYPE)),
    ) ?? false
  )
}

export function isBoundAgentV2Execution(
  execution: Pick<WorkflowRunNodeExecutionResponse, 'node_type' | 'process_data'>,
): boolean {
  const processData = execution.process_data
  return (
    execution.node_type === 'agent' &&
    typeof processData === 'object' &&
    processData !== null &&
    'workflow_agent_binding_id' in processData &&
    typeof processData.workflow_agent_binding_id === 'string' &&
    processData.workflow_agent_binding_id.length > 0
  )
}
