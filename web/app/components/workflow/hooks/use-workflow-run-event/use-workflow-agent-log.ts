import type { Emoji } from '@/app/components/tools/types'
import type { AgentLogItem, AgentLogStreamData, NodeTracing } from '@/types/workflow'
import { produce } from 'immer'
import { useCallback } from 'react'
import { useWorkflowStore } from '@/app/components/workflow/store/workflow'

const isEmoji = (value: unknown): value is Emoji =>
  typeof value === 'object' &&
  value !== null &&
  typeof (value as Emoji).content === 'string' &&
  typeof (value as Emoji).background === 'string'

const agentLogMetadata = (
  metadata: Record<string, unknown> | undefined,
): AgentLogItem['metadata'] => {
  if (!metadata) return undefined
  const narrowed: NonNullable<AgentLogItem['metadata']> = {}
  if (typeof metadata.elapsed_time === 'number') narrowed.elapsed_time = metadata.elapsed_time
  if (typeof metadata.provider === 'string') narrowed.provider = metadata.provider
  if (typeof metadata.icon === 'string' || isEmoji(metadata.icon)) narrowed.icon = metadata.icon
  if (typeof metadata.agent_node_version === 'string')
    narrowed.agent_node_version = metadata.agent_node_version
  if (typeof metadata.kind === 'string') narrowed.kind = metadata.kind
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
  const trace = tracing?.find(
    (node) => (node.node_execution_id ?? node.id) === data.node_execution_id,
  )
  if (!trace) return

  const existing = trace.execution_metadata?.agent_log
  if (existing && !Array.isArray(existing)) return

  const item = agentLogItemFromStream(data)
  const logs = [...(existing ?? [])]
  const index = logs.findIndex((log) => log.message_id === item.message_id)
  const current = logs[index]
  if (current) logs[index] = { ...current, ...item }
  else logs.push(item)

  trace.execution_metadata = { ...trace.execution_metadata, agent_log: logs }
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
