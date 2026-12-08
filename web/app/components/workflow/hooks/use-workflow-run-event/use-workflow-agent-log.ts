import type { AgentLogItem, AgentLogStreamData, NodeTracing } from '@/types/workflow'
import { produce } from 'immer'
import { useCallback } from 'react'
import { isWorkflowAgentToolLog } from '@/app/components/base/chat/workflow-agent-tool-activity'
import { useWorkflowStore } from '@/app/components/workflow/store/workflow'

const agentLogMetadata = (
  metadata: Record<string, unknown> | undefined,
): AgentLogItem['metadata'] => {
  if (!metadata) return undefined
  const narrowed: NonNullable<AgentLogItem['metadata']> = {}
  if (typeof metadata.elapsed_time === 'number') narrowed.elapsed_time = metadata.elapsed_time
  if (typeof metadata.provider === 'string') narrowed.provider = metadata.provider
  if (typeof metadata.icon === 'string') narrowed.icon = metadata.icon
  return Object.keys(narrowed).length > 0 ? narrowed : undefined
}

const agentLogItemFromStream = (data: AgentLogStreamData): AgentLogItem => ({
  node_execution_id: data.node_execution_id,
  message_id: data.id,
  node_id: data.node_id,
  parent_id: data.parent_id ?? undefined,
  label: data.label,
  data: data.data,
  error: data.error ?? undefined,
  status: data.status,
  metadata: agentLogMetadata(data.metadata),
})

export function recordAgentTraceLog(tracing: NodeTracing[] | undefined, data: AgentLogStreamData) {
  if (!tracing || isWorkflowAgentToolLog(data)) return

  const traceIndex = tracing.findIndex(
    (node) => (node.node_execution_id ?? node.id) === data.node_execution_id,
  )
  const trace = tracing[traceIndex]
  if (!trace) return

  const agentLog = trace.execution_metadata?.agent_log
  if (agentLog && !Array.isArray(agentLog)) return

  const logs = agentLog ? [...agentLog] : []
  const item = agentLogItemFromStream(data)
  const index = logs.findIndex((log) => log.message_id === item.message_id)
  const current = logs[index]
  if (current) logs[index] = { ...current, ...item }
  else logs.push(item)

  tracing[traceIndex] = {
    ...trace,
    execution_metadata: { ...trace.execution_metadata, agent_log: logs },
  }
}

export const useWorkflowAgentLog = () => {
  const workflowStore = useWorkflowStore()

  const handleWorkflowAgentLog = useCallback(
    (params: { data: AgentLogStreamData }) => {
      const { data } = params
      const { workflowRunningData, setWorkflowRunningData } = workflowStore.getState()
      if (!workflowRunningData) return

      setWorkflowRunningData(
        produce(workflowRunningData, (draft) => {
          recordAgentTraceLog(draft.tracing, data)
        }),
      )
    },
    [workflowStore],
  )

  return {
    handleWorkflowAgentLog,
  }
}
