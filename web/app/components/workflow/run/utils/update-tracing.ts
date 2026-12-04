import type { HumanInputFormData, NodeTracing } from '@/types/workflow'
import { BlockEnum, NodeRunningStatus } from '../../types'

// Iteration and Loop events use the canvas node ID. The resume snapshot sends their execution ID.
function getTraceKey(trace: NodeTracing) {
  if (trace.node_type === BlockEnum.Iteration || trace.node_type === BlockEnum.Loop)
    return trace.node_id

  return trace.node_execution_id ?? trace.id
}

// Resume snapshots in 1.17 use persisted indices and omit the live execution details.
export function startNodeTrace(tracing: NodeTracing[], data: NodeTracing) {
  const key = getTraceKey(data)
  const index = tracing.findIndex((trace) => getTraceKey(trace) === key)
  const current = tracing[index]
  const next = {
    ...current,
    ...data,
    id: current?.id ?? key,
    status: NodeRunningStatus.Running,
  }

  if (current) {
    next.index = current.index
    next.inputs ??= current.inputs
    next.extras = { ...current.extras, ...data.extras }
    tracing[index] = next
  } else {
    tracing.push(next)
  }
}

export function finishNodeTrace(tracing: NodeTracing[], data: NodeTracing) {
  const key = getTraceKey(data)
  const index = tracing.findIndex((trace) => getTraceKey(trace) === key)
  const current = tracing[index]
  if (!current) return false

  tracing[index] = {
    ...current,
    ...data,
    id: current.id,
    index: current.index,
    inputs: data.inputs ?? current.inputs,
    process_data: data.process_data ?? current.process_data,
    outputs: data.outputs ?? current.outputs,
    execution_metadata: data.execution_metadata ?? current.execution_metadata,
  }
  return true
}

// V1 forms use the execution ID as their form ID. Nested approvals are shown on their workflow tool.
export function pauseHumanInputTrace(tracing: NodeTracing[], data: HumanInputFormData) {
  const executionId = data.node_execution_id ?? data.form_id
  const trace =
    tracing.find((item) => (item.node_execution_id ?? item.id) === executionId) ??
    tracing.find(
      (item) =>
        item.node_id === data.node_id &&
        item.node_type === BlockEnum.Tool &&
        item.status === NodeRunningStatus.Running,
    )

  if (trace) trace.status = NodeRunningStatus.Paused
}
